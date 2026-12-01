import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from knowledge_graph import DenialGraph, load_denied, reason_group  # noqa: E402


def make_claims():
    rows = []
    # carrier A: mostly CO16 -> REBILLED; carrier B: mostly CO45 -> APPEALED; carrier C: tiny
    rows += [dict(carrier_name='A', diagnosis_code='D1', provider_id='P1', denial_reason='CO16', denial_category='REBILLED')] * 80
    rows += [dict(carrier_name='A', diagnosis_code='D2', provider_id='P1', denial_reason='CO29', denial_category='PENDING')] * 20
    rows += [dict(carrier_name='B', diagnosis_code='D1', provider_id='P2', denial_reason='CO45', denial_category='APPEALED')] * 90
    rows += [dict(carrier_name='B', diagnosis_code='D1', provider_id='P2', denial_reason='PR27', denial_category='WRITE_OFF')] * 10
    rows += [dict(carrier_name='C', diagnosis_code='D1', provider_id='P1', denial_reason='CO252', denial_category='APPEALED')] * 2
    df = pd.DataFrame(rows)
    df['service_date'] = pd.date_range('2021-01-01', periods=len(df), freq='D')
    return df


def test_carrier_drives_ranking_and_all_labels_kept():
    g = DenialGraph().fit(make_claims())
    assert set(g.reasons_) == {'CO16', 'CO29', 'CO45', 'PR27', 'CO252'}        # nothing merged or dropped
    assert g.suggest('A').table.code.iloc[0] == 'CO16'
    assert g.suggest('B').table.code.iloc[0] == 'CO45'


def test_drill_down_uses_diagnosis():
    g = DenialGraph(path='carrier_dx', smoothing=1.0).fit(make_claims())
    assert g.suggest('A', diagnosis='D2').table.code.iloc[0] == 'CO29'
    assert g.suggest('A', diagnosis='D1').table.code.iloc[0] == 'CO16'


def test_unseen_carrier_falls_back_to_prior_and_is_flagged():
    g = DenialGraph().fit(make_claims())
    s = g.suggest('ZZZ')
    assert s.low_support and 'not seen' in s.note
    assert s.table.code.iloc[0] == 'CO45'                                       # most frequent reason overall
    full = g.suggest('ZZZ', top=10).table.set_index('code').probability
    np.testing.assert_allclose(full.reindex(g.reasons_).to_numpy(), g.p0_['reason'] / g.p0_['reason'].sum(), atol=1e-6)


def test_low_support_flag_for_small_carrier():
    g = DenialGraph(min_support=20).fit(make_claims())
    assert g.suggest('C').low_support
    assert not g.suggest('A').low_support


def test_probabilities_sum_to_one_for_every_path():
    df = make_claims()
    for path in ('carrier', 'carrier_dx', 'carrier_prov', 'carrier_dx_prov', 'poe'):
        for backoff in (False, True):
            g = DenialGraph(path=path, group_backoff=backoff).fit(df)
            for target in ('reason', 'action'):
                P = g.predict_proba(df, target)
                np.testing.assert_allclose(P.sum(1), 1.0, atol=1e-6)


def test_action_modes():
    g = DenialGraph(path='poe').fit(make_claims())
    q = make_claims().iloc[:5]
    for mode in ('direct', 'via_reason', 'combined', 'known_reason'):
        P = g.predict_proba(q, 'action', action_mode=mode)
        np.testing.assert_allclose(P.sum(1), 1.0, atol=1e-6)
    s = g.suggest('A', target='action', reason='CO29')
    assert s.table.code.iloc[0] == 'PENDING'
    assert g.reason_action_table('CO45').action.iloc[0] == 'APPEALED'


def test_group_edges():
    assert reason_group('CO109') == 'CO' and reason_group('OAA1') == 'OAA' and reason_group('Custom3') == 'Custom'
    g = DenialGraph(group_backoff=True).fit(make_claims())
    assert g.suggest('A').table.code.iloc[0] == 'CO16'


def test_time_decay_prefers_recent_evidence():
    rows = [dict(carrier_name='A', diagnosis_code='D', provider_id='P', denial_reason='OLD', denial_category='X',
                 service_date=pd.Timestamp('2020-01-01'))] * 50
    rows += [dict(carrier_name='A', diagnosis_code='D', provider_id='P', denial_reason='NEW', denial_category='X',
                  service_date=pd.Timestamp('2021-12-01'))] * 30
    df = pd.DataFrame(rows)
    assert DenialGraph().fit(df).suggest('A').table.code.iloc[0] == 'OLD'
    assert DenialGraph(half_life_days=90).fit(df).suggest('A').table.code.iloc[0] == 'NEW'


def test_save_load_and_export(tmp_path):
    g = DenialGraph().fit(make_claims())
    p = g.save(tmp_path / 'g.joblib')
    g2 = DenialGraph.load(p)
    np.testing.assert_allclose(g.predict_proba(make_claims().iloc[:20]), g2.predict_proba(make_claims().iloc[:20]))
    files = g.export_edges(tmp_path / 'edges')
    assert all(f.exists() for f in files)
    e = pd.read_parquet(tmp_path / 'edges' / 'edges_carrier_reason.parquet')
    assert e.weight.sum() == len(make_claims())
    assert g.stats()['reasons'] == 5


def test_networkx_subgraph():
    g = DenialGraph().fit(make_claims())
    nx_graph = g.to_networkx('A', 'D1', 'P1')
    kinds = {d['kind'] for _, d in nx_graph.nodes(data=True)}
    assert {'carrier', 'reason', 'group', 'action'} <= kinds


def test_loader_never_returns_paid_claims(tmp_path):
    db = tmp_path / 't.db'
    con = sqlite3.connect(db)
    con.execute('create table claims (client_id text, carrier_name text, provider_id text, diagnosis_code text, subscriber_state text,'
                ' service_date text, denial_reason text, denial_category text, denial_status text)')
    con.executemany('insert into claims values (?,?,?,?,?,?,?,?,?)',
                    [('c', 'A', 'P', 'D', 'CA', '2021-01-01', 'CO16', 'X', 'DENIED'),
                     ('c', 'A', 'P', 'D', 'CA', '2021-01-02', 'CO16', 'DEFAULT', 'PAID'),
                     ('o', 'A', 'P', 'D', 'CA', '2021-01-03', 'CO16', 'X', 'DENIED')])
    con.commit(); con.close()
    df = load_denied('c', db)
    assert len(df) == 1 and (df.denial_category != 'DEFAULT').all()


def test_requires_columns():
    with pytest.raises(ValueError):
        DenialGraph().fit(pd.DataFrame({'carrier_name': ['A']}))


# ---------------------------------------------------------------- federation and carrier similarity
from knowledge_graph import SharedCounts  # noqa: E402

VOCAB_R = pd.Index(['CO16', 'CO29', 'CO45', 'PR27', 'CO252'])
VOCAB_A = pd.Index(['REBILLED', 'PENDING', 'APPEALED', 'WRITE_OFF'])


def hospital(carrier, reason, action, n, dx='D1', prov='P1'):
    return pd.DataFrame([dict(carrier_name=carrier, diagnosis_code=dx, provider_id=prov, denial_reason=reason,
                              denial_category=action)] * n)


def test_vocabulary_must_cover_labels():
    with pytest.raises(ValueError):
        DenialGraph().fit(hospital('A', 'CO16', 'REBILLED', 5), reasons=pd.Index(['CO29']), actions=VOCAB_A)


def test_shared_counts_help_a_carrier_unseen_locally():
    h1 = pd.concat([hospital('X', 'CO16', 'REBILLED', 200), hospital('Y', 'CO45', 'APPEALED', 50)])
    h2 = pd.concat([hospital('Y', 'CO29', 'PENDING', 60), hospital('Z', 'PR27', 'WRITE_OFF', 40)])
    sc = DenialGraph().fit(h1, reasons=VOCAB_R, actions=VOCAB_A).share_counts()
    local = DenialGraph().fit(h2, reasons=VOCAB_R, actions=VOCAB_A)
    assert local.suggest('X').table.code.iloc[0] != 'CO16'
    local.set_shared(sc)
    s = local.suggest('X')
    assert s.table.code.iloc[0] == 'CO16' and s.low_support
    np.testing.assert_allclose(local.predict_proba(h2.iloc[:10]).sum(1), 1.0, atol=1e-6)
    local.set_shared(None)
    assert local.suggest('X').table.code.iloc[0] != 'CO16'


def test_shared_counts_hold_only_carrier_level_aggregates():
    g = DenialGraph().fit(pd.concat([hospital('X', 'CO16', 'REBILLED', 30), hospital('X', 'CO29', 'PENDING', 3)]),
                          reasons=VOCAB_R, actions=VOCAB_A)
    assert set(vars(g.share_counts())) == {'carriers', 'reasons', 'actions', 'reason', 'action', 'n_sources', 'min_count', 'noise'}
    sup = g.share_counts(min_count=5)
    assert sup.reason.sum() == 30 and sup.reason.nnz == 1                      # the 3-claim cell is suppressed
    noisy = g.share_counts(noise=2.0, seed=1)
    assert (noisy.reason.data > 0).all() and noisy.reason.sum() != g.share_counts().reason.sum()
    assert g.share_counts(noise=2.0, seed=1).reason.sum() == noisy.reason.sum()  # reproducible


def test_merge_sums_counts_and_checks_vocabulary():
    a = DenialGraph().fit(hospital('X', 'CO16', 'REBILLED', 10), reasons=VOCAB_R, actions=VOCAB_A).share_counts()
    b = DenialGraph().fit(pd.concat([hospital('X', 'CO16', 'REBILLED', 5), hospital('Y', 'CO45', 'APPEALED', 7)]),
                          reasons=VOCAB_R, actions=VOCAB_A).share_counts()
    m = SharedCounts.merge([a, b])
    assert m.n_sources == 2 and set(m.carriers) == {'X', 'Y'} and m.reason.sum() == 22
    other = DenialGraph().fit(hospital('X', 'CO16', 'REBILLED', 3), reasons=VOCAB_R[::-1], actions=VOCAB_A).share_counts()
    with pytest.raises(ValueError):
        SharedCounts.merge([a, other])
    g = DenialGraph().fit(hospital('X', 'CO16', 'REBILLED', 3), reasons=VOCAB_R[::-1], actions=VOCAB_A)
    with pytest.raises(ValueError):
        g.set_shared(a)


def test_similar_carriers_neighbours_and_probabilities():
    df = pd.concat([hospital('BIG1', 'CO16', 'REBILLED', 160, 'D1', 'P1'), hospital('BIG1', 'CO29', 'PENDING', 40, 'D1', 'P1'),
                    hospital('BIG2', 'CO45', 'APPEALED', 160, 'D2', 'P2'), hospital('BIG2', 'PR27', 'WRITE_OFF', 40, 'D2', 'P2'),
                    hospital('SMALL1', 'CO16', 'REBILLED', 3, 'D1', 'P1'), hospital('SMALL2', 'CO45', 'APPEALED', 3, 'D2', 'P2')])
    g = DenialGraph(similar_carriers=1, min_neighbour_claims=50).fit(df)
    assert g.similar_to('SMALL1').carrier.iloc[0] == 'BIG1'
    assert g.similar_to('SMALL2').carrier.iloc[0] == 'BIG2'
    assert g.similar_to('NOPE').empty and DenialGraph().fit(df).similar_to('SMALL1').empty
    P = g.predict_proba(df.iloc[::25])
    np.testing.assert_allclose(P.sum(1), 1.0, atol=1e-6)
    assert g.stats()['similar_edges'] == len(g.carriers_)
    assert g.suggest('UNKNOWN').table.probability.iloc[0] > 0
    assert 'similar' in {d['kind'] for _, d in g.to_networkx('SMALL1').nodes(data=True)}


def test_similarity_borrows_strength_for_a_one_claim_carrier():
    rows = [hospital('BIG1', 'CO16', 'REBILLED', 200, 'D1', 'P1'), hospital('BIG2', 'CO45', 'APPEALED', 200, 'D2', 'P2'),
            hospital('TINY', 'CO45', 'APPEALED', 1, 'D1', 'P1')]            # TINY looks like BIG1 but saw one CO45
    df = pd.concat(rows)
    plain = DenialGraph(smoothing=10).fit(df).suggest('TINY').table.set_index('code').probability
    similar = DenialGraph(smoothing=10, similar_carriers=1, min_neighbour_claims=50).fit(df).suggest('TINY').table.set_index('code').probability
    assert similar['CO16'] > plain['CO16']


def test_similarity_export_and_roundtrip(tmp_path):
    df = pd.concat([hospital('BIG1', 'CO16', 'REBILLED', 100), hospital('BIG2', 'CO45', 'APPEALED', 100), hospital('S', 'CO16', 'REBILLED', 2)])
    g = DenialGraph(similar_carriers=1, min_neighbour_claims=50).fit(df)
    files = g.export_edges(tmp_path)
    assert (tmp_path / 'edges_carrier_similar.parquet') in files
    g2 = DenialGraph.load(g.save(tmp_path / 'g.joblib'))
    np.testing.assert_allclose(g.predict_proba(df.iloc[::20]), g2.predict_proba(df.iloc[::20]))
