"""
Synthetic but realistic US healthcare claims generator (multi-client).

Writes new clients into the claims DB without touching existing clients.
  python generate_synthetic_claims.py            # generate + store + write reference CSVs
  python generate_synthetic_claims.py --dry-run  # generate and print stats only

Realism rules
  * Real US payer brand names (national, BCBS plans, Medicare MACs / Advantage, Medicaid + MCOs,
    workers comp, auto/PIP, TRICARE) x products x state entities -> high-cardinality carrier_name.
  * Real CPT/HCPCS codes; each client has a chargemaster: one fixed charge per CPT per client.
  * Allowed amount is a fixed function of (payer, CPT); paid = allowed - patient responsibility.
  * Denials carry X12 Claim Adjustment Reason Codes (group + code, e.g. CO16) with realistic
    payer / specialty dependence; denial_category is the follow-up action (source-data convention).
  * Overall denial rate ~10-13%, long-tailed reason and action distributions, per-client behaviour.
"""
import argparse
import sqlite3
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).parent
DB_PATH = HERE / 'data' / 'claims_database.db'
REF_DIR = HERE / 'data' / 'synthetic'
DENIAL_SCALE = 1.25
START, END = pd.Timestamp('2023-01-01'), pd.Timestamp('2025-06-30')

# ----------------------------------------------------------------------------- clients
CLIENTS = {
    'hospital_a': dict(label='Academic medical center (fictional)', state='TX', n=120_000, charge_mult=1.45,
                       denial_mult=1.00, n_providers=140, n_sub_div=5,
                       neighbours=['OK', 'LA', 'NM'],
                       mix=dict(EM_OFF=.14, EM_HOSP=.13, ER=.14, LAB=.16, RAD_BASIC=.08, IMG_ADV=.08, CARDIO=.05,
                                SURG=.06, PROC_MINOR=.04, INFUS=.04, BEHAV=.02, PT=.02, EM_PREV=.02, VACC=.01, OB=.01),
                       age_mu=(52, 20), type_mix=dict(COMM=.40, MCARE=.14, MA=.16, MCAID=.20, WC=.02, AUTO=.03, TRICARE=.05),
                       action_style=dict(REBILLED_E=1.3, REBILLED_F=0.5)),
    'hospital_b': dict(label='Orthopedic and spine institute (fictional)', state='FL', n=80_000, charge_mult=1.10,
                       denial_mult=0.80, n_providers=70, n_sub_div=4,
                       neighbours=['GA', 'AL'],
                       mix=dict(EM_OFF=.22, PT=.28, RAD_BASIC=.12, IMG_ADV=.10, PROC_MINOR=.12, SURG=.08, LAB=.03,
                                ER=.02, EM_HOSP=.01, INFUS=.01, CARDIO=.01),
                       age_mu=(58, 17), type_mix=dict(COMM=.30, MCARE=.12, MA=.26, MCAID=.04, WC=.08, AUTO=.17, TRICARE=.03),
                       action_style=dict(APPEALED=1.4, RECORD_SUBMISSION=1.5, REBILLED_E=0.8)),
    'hospital_c': dict(label='Family and pediatric primary care group (fictional)', state='OH', n=50_000, charge_mult=0.90,
                       denial_mult=0.95, n_providers=45, n_sub_div=3,
                       neighbours=['PA', 'KY', 'IN', 'MI', 'WV'],
                       mix=dict(EM_OFF=.28, EM_PREV=.20, LAB=.20, VACC=.14, PROC_MINOR=.04, BEHAV=.06, RAD_BASIC=.03,
                                OB=.02, CARDIO=.01, EM_HOSP=.01, PT=.01),
                       age_mu=(30, 22), type_mix=dict(COMM=.40, MCARE=.07, MA=.08, MCAID=.38, WC=.01, AUTO=.02, TRICARE=.04),
                       action_style=dict(REBILLED_F=3.0, PATIENT_BILLED=1.3, REBILLED_E=0.9)),
}

# ----------------------------------------------------------------------------- CPT catalog
# code: (group, short descriptor, national base charge USD, (age_min, age_max), sex_filter, pos, unit_choices)
A = (0, 120)
CPT = {
    '99202': ('EM_OFF', 'New pt office visit, straightforward', 130, A, None, '11', (1,)),
    '99203': ('EM_OFF', 'New pt office visit, low', 205, A, None, '11', (1,)),
    '99204': ('EM_OFF', 'New pt office visit, moderate', 315, A, None, '11', (1,)),
    '99205': ('EM_OFF', 'New pt office visit, high', 415, A, None, '11', (1,)),
    '99212': ('EM_OFF', 'Est pt office visit, straightforward', 110, A, None, '11', (1,)),
    '99213': ('EM_OFF', 'Est pt office visit, low', 180, A, None, '11', (1,)),
    '99214': ('EM_OFF', 'Est pt office visit, moderate', 260, A, None, '11', (1,)),
    '99215': ('EM_OFF', 'Est pt office visit, high', 355, A, None, '11', (1,)),
    '99381': ('EM_PREV', 'Preventive visit new, infant', 210, (0, 0), None, '11', (1,)),
    '99382': ('EM_PREV', 'Preventive visit new, 1-4y', 225, (1, 4), None, '11', (1,)),
    '99383': ('EM_PREV', 'Preventive visit new, 5-11y', 235, (5, 11), None, '11', (1,)),
    '99384': ('EM_PREV', 'Preventive visit new, 12-17y', 260, (12, 17), None, '11', (1,)),
    '99385': ('EM_PREV', 'Preventive visit new, 18-39y', 270, (18, 39), None, '11', (1,)),
    '99391': ('EM_PREV', 'Preventive visit est, infant', 190, (0, 0), None, '11', (1,)),
    '99392': ('EM_PREV', 'Preventive visit est, 1-4y', 200, (1, 4), None, '11', (1,)),
    '99393': ('EM_PREV', 'Preventive visit est, 5-11y', 210, (5, 11), None, '11', (1,)),
    '99394': ('EM_PREV', 'Preventive visit est, 12-17y', 230, (12, 17), None, '11', (1,)),
    '99395': ('EM_PREV', 'Preventive visit est, 18-39y', 240, (18, 39), None, '11', (1,)),
    '99396': ('EM_PREV', 'Preventive visit est, 40-64y', 265, (40, 64), None, '11', (1,)),
    '99397': ('EM_PREV', 'Preventive visit est, 65+', 285, (65, 120), None, '11', (1,)),
    '99221': ('EM_HOSP', 'Initial hospital care, straightforward', 270, (18, 120), None, '21', (1,)),
    '99222': ('EM_HOSP', 'Initial hospital care, moderate', 365, (18, 120), None, '21', (1,)),
    '99223': ('EM_HOSP', 'Initial hospital care, high', 540, (18, 120), None, '21', (1,)),
    '99232': ('EM_HOSP', 'Subsequent hospital care, moderate', 195, (18, 120), None, '21', (1,)),
    '99233': ('EM_HOSP', 'Subsequent hospital care, high', 285, (18, 120), None, '21', (1,)),
    '99238': ('EM_HOSP', 'Hospital discharge day, <=30 min', 190, (18, 120), None, '21', (1,)),
    '99281': ('ER', 'ED visit, level 1', 115, A, None, '23', (1,)),
    '99282': ('ER', 'ED visit, level 2', 230, A, None, '23', (1,)),
    '99283': ('ER', 'ED visit, level 3', 420, A, None, '23', (1,)),
    '99284': ('ER', 'ED visit, level 4', 710, A, None, '23', (1,)),
    '99285': ('ER', 'ED visit, level 5', 1050, A, None, '23', (1,)),
    '36415': ('LAB', 'Venipuncture', 28, A, None, '81', (1,)),
    '80048': ('LAB', 'Basic metabolic panel', 85, A, None, '81', (1,)),
    '80053': ('LAB', 'Comprehensive metabolic panel', 120, A, None, '81', (1,)),
    '80061': ('LAB', 'Lipid panel', 105, (18, 120), None, '81', (1,)),
    '81001': ('LAB', 'Urinalysis, automated with microscopy', 45, A, None, '81', (1,)),
    '82947': ('LAB', 'Glucose, quantitative', 38, A, None, '81', (1,)),
    '83036': ('LAB', 'Hemoglobin A1c', 78, (18, 120), None, '81', (1,)),
    '84443': ('LAB', 'TSH', 95, (18, 120), None, '81', (1,)),
    '85025': ('LAB', 'CBC with automated differential', 72, A, None, '81', (1,)),
    '87086': ('LAB', 'Urine culture, colony count', 64, A, None, '81', (1,)),
    '87880': ('LAB', 'Strep A, rapid immunoassay', 58, A, None, '81', (1,)),
    '71046': ('RAD_BASIC', 'Chest X-ray, 2 views', 215, A, None, '22', (1,)),
    '72100': ('RAD_BASIC', 'Lumbosacral spine X-ray, 2-3 views', 240, (10, 120), None, '22', (1,)),
    '73030': ('RAD_BASIC', 'Shoulder X-ray, min 2 views', 205, A, None, '22', (1,)),
    '73560': ('RAD_BASIC', 'Knee X-ray, 1-2 views', 195, A, None, '22', (1,)),
    '73610': ('RAD_BASIC', 'Ankle X-ray, min 3 views', 200, A, None, '22', (1,)),
    '70450': ('IMG_ADV', 'CT head/brain without contrast', 1250, (1, 120), None, '22', (1,)),
    '70553': ('IMG_ADV', 'MRI brain without and with contrast', 3200, (3, 120), None, '22', (1,)),
    '71250': ('IMG_ADV', 'CT thorax without contrast', 1450, (18, 120), None, '22', (1,)),
    '72148': ('IMG_ADV', 'MRI lumbar spine without contrast', 2350, (12, 120), None, '22', (1,)),
    '73221': ('IMG_ADV', 'MRI upper extremity joint without contrast', 2200, (8, 120), None, '22', (1,)),
    '73721': ('IMG_ADV', 'MRI lower extremity joint without contrast', 2250, (8, 120), None, '22', (1,)),
    '74177': ('IMG_ADV', 'CT abdomen and pelvis with contrast', 2100, (18, 120), None, '22', (1,)),
    '76700': ('IMG_ADV', 'Ultrasound abdomen, complete', 640, A, None, '22', (1,)),
    '77067': ('IMG_ADV', 'Screening mammography, bilateral', 480, (40, 120), 'F', '22', (1,)),
    '93000': ('CARDIO', 'Electrocardiogram, 12-lead', 120, (18, 120), None, '11', (1,)),
    '93306': ('CARDIO', 'Echocardiogram, complete with Doppler', 1450, (18, 120), None, '22', (1,)),
    '93015': ('CARDIO', 'Cardiovascular stress test', 640, (18, 120), None, '22', (1,)),
    '97110': ('PT', 'Therapeutic exercise, per 15 min', 95, (8, 120), None, '11', (1, 2, 3)),
    '97112': ('PT', 'Neuromuscular re-education, per 15 min', 100, (8, 120), None, '11', (1, 2)),
    '97140': ('PT', 'Manual therapy, per 15 min', 92, (8, 120), None, '11', (1, 2)),
    '97530': ('PT', 'Therapeutic activities, per 15 min', 105, (8, 120), None, '11', (1, 2, 3)),
    '97161': ('PT', 'PT evaluation, low complexity', 210, (8, 120), None, '11', (1,)),
    '97035': ('PT', 'Ultrasound therapy, per 15 min', 58, (8, 120), None, '11', (1,)),
    '20610': ('PROC_MINOR', 'Arthrocentesis/injection, major joint', 330, (14, 120), None, '11', (1,)),
    '20553': ('PROC_MINOR', 'Trigger point injection, 3+ muscles', 260, (14, 120), None, '11', (1,)),
    '64483': ('PROC_MINOR', 'Transforaminal epidural injection, lumbar', 1650, (18, 120), None, '24', (1,)),
    '11102': ('PROC_MINOR', 'Tangential skin biopsy, single lesion', 285, A, None, '11', (1,)),
    '17000': ('PROC_MINOR', 'Destruction premalignant lesion, first', 175, (18, 120), None, '11', (1,)),
    '12002': ('PROC_MINOR', 'Simple wound repair, 2.6-7.5 cm', 360, A, None, '11', (1,)),
    '29881': ('SURG', 'Knee arthroscopy with meniscectomy', 7800, (18, 120), None, '24', (1,)),
    '27447': ('SURG', 'Total knee arthroplasty', 33500, (45, 120), None, '21', (1,)),
    '45378': ('SURG', 'Diagnostic colonoscopy', 2850, (18, 120), None, '24', (1,)),
    '43239': ('SURG', 'EGD with biopsy', 2650, (18, 120), None, '24', (1,)),
    '47562': ('SURG', 'Laparoscopic cholecystectomy', 14500, (18, 120), None, '22', (1,)),
    '66984': ('SURG', 'Cataract surgery with IOL', 4900, (45, 120), None, '24', (1,)),
    '49505': ('SURG', 'Inguinal hernia repair', 8100, (18, 120), None, '22', (1,)),
    '63030': ('SURG', 'Lumbar laminotomy, 1 interspace', 15800, (18, 120), None, '22', (1,)),
    '90471': ('VACC', 'Immunization administration, first', 48, A, None, '11', (1,)),
    '90460': ('VACC', 'Immunization admin, <=18y with counseling', 52, (0, 18), None, '11', (1, 2)),
    '90686': ('VACC', 'Influenza vaccine, quadrivalent', 48, A, None, '11', (1,)),
    '90715': ('VACC', 'Tdap vaccine', 118, (7, 120), None, '11', (1,)),
    '90670': ('VACC', 'Pneumococcal conjugate vaccine, 13-valent', 285, A, None, '11', (1,)),
    '96365': ('INFUS', 'IV infusion, therapeutic, first hour', 540, A, None, '22', (1,)),
    '96372': ('INFUS', 'Therapeutic injection, SC/IM', 95, A, None, '11', (1,)),
    'J1745': ('INFUS', 'Infliximab injection, 10 mg', 105, (6, 120), None, '22', (10, 20, 30, 40)),
    'J0897': ('INFUS', 'Denosumab injection, 1 mg', 22, (40, 120), None, '11', (60,)),
    '90791': ('BEHAV', 'Psychiatric diagnostic evaluation', 330, (5, 120), None, '11', (1,)),
    '90834': ('BEHAV', 'Psychotherapy, 45 min', 195, (5, 120), None, '11', (1,)),
    '90837': ('BEHAV', 'Psychotherapy, 60 min', 255, (5, 120), None, '11', (1,)),
    '59400': ('OB', 'Routine obstetric care, vaginal delivery', 5600, (18, 44), 'F', '21', (1,)),
    '59510': ('OB', 'Routine obstetric care, cesarean delivery', 6500, (18, 44), 'F', '21', (1,)),
    '59025': ('OB', 'Fetal non-stress test', 190, (18, 44), 'F', '11', (1,)),
}
GROUPS = sorted({v[0] for v in CPT.values()})

# real ICD-10-CM codes per CPT group
DX = {
    'EM_OFF': ['I10', 'E11.9', 'E78.5', 'J06.9', 'J45.909', 'M54.50', 'K21.9', 'F41.9', 'F32.A', 'N39.0', 'R51.9', 'J02.9', 'L30.9', 'E03.9', 'G43.909'],
    'EM_PREV': ['Z00.00', 'Z00.01', 'Z00.129', 'Z23', 'Z13.220', 'Z00.121'],
    'EM_HOSP': ['I50.9', 'J18.9', 'N39.0', 'I48.91', 'E11.65', 'J44.1', 'K92.2', 'N17.9', 'A41.9'],
    'ER': ['R07.9', 'R10.9', 'R51.9', 'S01.01XA', 'S61.411A', 'J20.9', 'R55', 'N20.0', 'A09', 'S93.401A', 'S06.0X0A'],
    'LAB': ['E11.9', 'E78.5', 'Z00.00', 'D64.9', 'N18.30', 'R73.03', 'E03.9', 'Z13.220', 'J02.9', 'N39.0'],
    'RAD_BASIC': ['R07.9', 'J18.9', 'M25.561', 'S52.501A', 'M54.50', 'M79.604', 'M25.511', 'S93.401A'],
    'IMG_ADV': ['R51.9', 'M54.16', 'M25.511', 'S83.511A', 'R10.9', 'C34.90', 'C50.911', 'M51.26', 'G43.909'],
    'CARDIO': ['I10', 'I25.10', 'I48.91', 'R00.0', 'I50.9', 'R07.9'],
    'PT': ['M54.50', 'M25.561', 'M62.81', 'M17.11', 'M75.100', 'G56.00', 'S83.511A', 'M54.16'],
    'PROC_MINOR': ['M17.11', 'M54.16', 'L82.1', 'D22.9', 'M75.100', 'M25.561', 'S61.411A'],
    'SURG': ['M17.11', 'K80.20', 'K57.30', 'Z12.11', 'H25.9', 'K40.90', 'K35.80', 'S83.511A', 'M51.26'],
    'VACC': ['Z23'],
    'INFUS': ['C50.911', 'D50.9', 'E86.0', 'K50.90', 'M05.79', 'M81.0'],
    'BEHAV': ['F32.A', 'F41.1', 'F43.10', 'F90.9', 'F41.9'],
    'OB': ['Z34.90', 'O80', 'O82', 'O09.90'],
}
GROUP_FACTOR = dict(EM_OFF=.9, EM_PREV=.6, EM_HOSP=1.0, ER=1.0, LAB=.75, RAD_BASIC=.9, IMG_ADV=1.7, CARDIO=1.0, PT=1.35,
                    PROC_MINOR=1.1, SURG=1.5, VACC=.7, INFUS=1.4, BEHAV=1.1, OB=1.0)
POS_ALL = ['11', '21', '22', '23', '24', '81']

# ----------------------------------------------------------------------------- payers
STATE_NAMES = dict(TX='Texas', OK='Oklahoma', LA='Louisiana', NM='New Mexico', FL='Florida', GA='Georgia', AL='Alabama',
                   OH='Ohio', PA='Pennsylvania', KY='Kentucky', IN='Indiana', MI='Michigan', WV='West Virginia')
NATIONAL = {  # brand: (products, weight, payer_id or None)
    'UnitedHealthcare': (['Choice Plus', 'Navigate', 'Options PPO', 'Select Plus', 'Core HMO', 'Surest'], 10, '87726'),
    'Aetna': (['Choice POS II', 'HMO', 'Open Access Managed Choice', 'Select', 'Open Choice PPO'], 7, '60054'),
    'Cigna': (['Open Access Plus', 'LocalPlus', 'PPO', 'Connect', 'EPO'], 6, '62308'),
    'Humana': (['PPO', 'HMO', 'ChoiceCare', 'POS'], 3.5, '61101'),
    'Anthem Blue Cross and Blue Shield': (['PPO', 'HMO', 'EPO', 'Blue Access'], 3, None),
    'Kaiser Permanente': (['HMO', 'Added Choice POS'], 1.2, None),
    'Molina Healthcare': (['Marketplace'], .8, None),
    'Ambetter': (['Balanced Care', 'Secure Care'], 1.2, None),
    'Oscar Health': (['Silver', 'Gold'], .7, None),
    'Health Net': (['PPO', 'HMO'], .6, None),
    'Meritain Health': (['Self-Funded PPO'], 1.0, None),
    'Oxford Health Plans': (['Freedom', 'Liberty'], .3, None),
    'Coventry Health Care': (['PPO'], .2, None),
    'Multiplan': (['PHCS PPO'], .6, None),
}
BCBS = {  # plan: (home states, payer id)
    'Blue Cross and Blue Shield of Texas': (['TX'], '84980'), 'Florida Blue': (['FL'], '00590'),
    'Anthem Blue Cross and Blue Shield of Ohio': (['OH'], None), 'Blue Cross Blue Shield of Oklahoma': (['OK'], None),
    'Blue Cross and Blue Shield of Louisiana': (['LA'], None), 'Blue Cross and Blue Shield of New Mexico': (['NM'], None),
    'Blue Cross and Blue Shield of Georgia': (['GA'], None), 'Blue Cross and Blue Shield of Alabama': (['AL'], None),
    'Highmark Blue Cross Blue Shield': (['PA', 'WV'], None), 'Independence Blue Cross': (['PA'], None),
    'Anthem Blue Cross and Blue Shield of Kentucky': (['KY'], None), 'Anthem Blue Cross and Blue Shield of Indiana': (['IN'], None),
    'Blue Cross Blue Shield of Michigan': (['MI'], None), 'Blue Cross and Blue Shield of Illinois': (['IL'], None),
    'Blue Cross and Blue Shield of Arizona': (['AZ'], None), 'Blue Cross and Blue Shield of Kansas City': (['MO'], None),
    'Blue Cross and Blue Shield of North Carolina': (['NC'], None), 'Blue Cross and Blue Shield of Tennessee': (['TN'], None),
    'Blue Cross of Idaho': (['ID'], None), 'Wellmark Blue Cross and Blue Shield': (['IA'], None),
    'Premera Blue Cross': (['WA'], None), 'Regence BlueCross BlueShield': (['OR', 'UT'], None),
    'Horizon Blue Cross Blue Shield of New Jersey': (['NJ'], None), 'CareFirst BlueCross BlueShield': (['MD', 'DC'], None),
    'Empire BlueCross BlueShield': (['NY'], None), 'Blue Cross and Blue Shield of Massachusetts': (['MA'], None),
    'Blue Cross Blue Shield of South Carolina': (['SC'], None), 'Blue Cross and Blue Shield of Minnesota': (['MN'], None),
    'Blue Cross Blue Shield of Nebraska': (['NE'], None), 'Blue Cross and Blue Shield of Vermont': (['VT'], None),
}
BCBS_PRODUCTS = ['PPO', 'HMO', 'Blue Choice', 'Federal Employee Program', 'BlueCard']
MACS = {'Novitas Solutions (JH)': ['TX', 'OK', 'LA', 'NM', 'PA'], 'First Coast Service Options (JN)': ['FL'],
        'Palmetto GBA (JJ)': ['GA', 'AL'], 'CGS Administrators (J15)': ['OH', 'KY'],
        'National Government Services (J6)': ['IL'], 'WPS Government Health Administrators (J5)': ['IN', 'MI'],
        'Noridian Healthcare Solutions (JF)': ['AZ']}
MA_BRANDS = ['Humana Gold Plus HMO', 'UnitedHealthcare AARP Medicare Advantage', 'Aetna Medicare Advantage', 'WellCare Medicare Advantage',
             'Devoted Health', 'Clover Health', 'Anthem Medicare Advantage', 'Cigna-HealthSpring Preferred', 'Kaiser Permanente Senior Advantage',
             'Alignment Healthcare', 'Molina Medicare Complete Care', 'SCAN Health Plan', 'Florida Blue Medicare', 'Blue Cross Medicare Advantage']
MCAID_FFS = {'TX': 'Texas Medicaid (TMHP)', 'OK': 'Oklahoma SoonerCare', 'LA': 'Louisiana Medicaid', 'NM': 'New Mexico Centennial Care',
             'FL': 'Florida Medicaid', 'GA': 'Georgia Medicaid', 'AL': 'Alabama Medicaid', 'OH': 'Ohio Medicaid',
             'PA': 'Pennsylvania Medical Assistance', 'KY': 'Kentucky Medicaid', 'IN': 'Indiana Health Coverage Programs',
             'MI': 'Michigan Medicaid', 'WV': 'West Virginia Medicaid'}
MCAID_MCO = ['Molina Healthcare of {S}', 'UnitedHealthcare Community Plan of {S}', 'Aetna Better Health of {S}', 'Amerigroup {S}',
             'Sunshine Health {S}', 'CareSource {S}', 'Superior HealthPlan {S}', 'Buckeye Health Plan {S}', 'Humana Healthy Horizons in {S}',
             'WellCare of {S}', 'Anthem Medicaid {S}', 'Community Health Choice {S}']
OTHER = {'WC': ['Liberty Mutual Workers Compensation', 'Travelers Workers Compensation', 'Zurich American Insurance (WC)', 'The Hartford Workers Comp',
                'Sedgwick Claims Management', 'Gallagher Bassett', 'CorVel Corporation', 'Broadspire', 'ESIS', 'Texas Mutual Insurance',
                'BrickStreet Insurance', 'Ohio Bureau of Workers Compensation', 'Florida Workers Comp Pool', 'Amerisure', 'Hanover Insurance (WC)'],
         'AUTO': ['State Farm Auto PIP', 'GEICO Auto PIP', 'Progressive Auto PIP', 'Allstate Auto PIP', 'USAA Auto PIP', 'Farmers Insurance Auto',
                  'Liberty Mutual Auto', 'Nationwide Auto', 'Direct General Insurance', 'Security National Insurance', 'Mercury Insurance Auto',
                  'Travelers Auto', 'Erie Insurance Auto', 'American Family Auto', 'Safeco Auto'],
         'TRICARE': ['TRICARE East (Humana Military)', 'TRICARE West (Health Net Federal Services)', 'TRICARE For Life', 'VA Community Care Network',
                     'Champva']}
TYPE_BASE = dict(COMM=.075, MCARE=.045, MA=.10, MCAID=.10, WC=.15, AUTO=.16, TRICARE=.06)
TYPE_RATE = dict(COMM=(.45, .65), MCARE=(.30, .30), MA=(.29, .32), MCAID=(.22, .26), WC=(.50, .62), AUTO=(.58, .72), TRICARE=(.30, .34))
TYPE_PR = dict(COMM=[(0, .30), (.1, .20), (.2, .30), (.3, .20)], MCARE=[(0, .35), (.2, .65)], MA=[(0, .35), (.1, .25), (.2, .40)],
               MCAID=[(0, 1.0)], WC=[(0, 1.0)], AUTO=[(0, .1), (.2, .9)], TRICARE=[(0, .5), (.15, .5)])

# ----------------------------------------------------------------------------- CARC (X12 Claim Adjustment Reason Codes)
CARC = {  # key: (group, code, base weight, X12 description - paraphrased)
    'CO16': ('CO', '16', 14, 'Claim/service lacks information or has submission/billing error(s)'),
    'CO197': ('CO', '197', 11, 'Precertification/authorization/notification/pre-treatment absent'),
    'CO50': ('CO', '50', 9, 'Non-covered: not deemed a medical necessity by the payer'),
    'CO97': ('CO', '97', 7, 'Benefit included in payment/allowance for another service already adjudicated'),
    'CO22': ('CO', '22', 7, 'May be covered by another payer per coordination of benefits'),
    'CO18': ('CO', '18', 6, 'Exact duplicate claim/service'),
    'CO109': ('CO', '109', 5, 'Claim/service not covered by this payer; must be billed to the correct payer'),
    'CO29': ('CO', '29', 5, 'The time limit for filing has expired'),
    'CO27': ('CO', '27', 4, 'Expenses incurred after coverage terminated'),
    'CO31': ('CO', '31', 4, 'Patient cannot be identified as our insured'),
    'CO204': ('CO', '204', 4, 'Service/equipment/drug not covered under the patient current benefit plan'),
    'CO11': ('CO', '11', 4, 'The diagnosis is inconsistent with the procedure'),
    'CO45': ('CO', '45', 4, 'Charge exceeds fee schedule/maximum allowable or contracted/legislated fee arrangement'),
    'CO4': ('CO', '4', 3, 'Procedure code inconsistent with the modifier used or a required modifier is missing'),
    'CO151': ('CO', '151', 3, 'Payment adjusted: information submitted does not support this many/frequency of services'),
    'CO252': ('CO', '252', 3, 'An attachment/other documentation is required to adjudicate this claim/service'),
    'CO242': ('CO', '242', 3, 'Services not provided by network/primary care providers'),
    'CO96': ('CO', '96', 3, 'Non-covered charge(s)'),
    'PR1': ('PR', '1', 3, 'Deductible amount'),
    'CO5': ('CO', '5', 2, 'Procedure code/bill type inconsistent with the place of service'),
    'CO167': ('CO', '167', 2, 'This (these) diagnosis(es) is (are) not covered'),
    'CO119': ('CO', '119', 1.5, 'Benefit maximum for this time period or occurrence has been reached'),
    'OA18': ('OA', '18', 1.5, 'Exact duplicate claim/service (other adjustment)'),
    'PR204': ('PR', '204', 1.5, 'Service not covered under current benefit plan (patient responsibility)'),
    'PR27': ('PR', '27', 1.5, 'Expenses incurred after coverage terminated (patient responsibility)'),
    'CO24': ('CO', '24', 1, 'Charges covered under a capitation agreement/managed care plan'),
}
CK = list(CARC)
CBASE = np.array([CARC[k][2] for k in CK], float)
GRP_MULT = {'IMG_ADV': dict(CO197=4, CO50=3, CO151=1.5), 'SURG': dict(CO197=3, CO50=2.5, CO97=1.5),
            'PT': dict(CO151=4, CO119=4, CO197=1.5, CO50=1.5), 'LAB': dict(CO50=1.5, CO97=2.5, CO167=2, CO11=2),
            'EM_OFF': dict(CO97=1.5, CO16=1.2, CO4=1.5), 'EM_PREV': dict(CO204=3, CO27=1.5, CO31=1.5),
            'ER': dict(CO22=2, CO31=1.5, CO27=1.5, CO50=1.5), 'EM_HOSP': dict(CO22=1.5, CO27=1.5, CO197=2),
            'VACC': dict(CO204=2, CO97=1.5), 'BEHAV': dict(CO197=1.5, CO242=2, CO151=2),
            'INFUS': dict(CO197=3, CO50=2), 'OB': dict(CO22=1.5, CO197=1.5), 'PROC_MINOR': dict(CO97=1.8, CO4=2, CO197=1.5),
            'CARDIO': dict(CO50=1.5, CO151=1.3), 'RAD_BASIC': dict(CO50=1.3, CO97=1.3)}
TYPE_MULT = {'MA': dict(CO197=2, CO50=1.5, CO242=1.5), 'MCAID': dict(CO31=2.5, CO27=2, CO29=1.8, CO204=1.5, CO109=1.5),
             'WC': dict(CO109=3, CO31=2, CO16=1.3), 'AUTO': dict(CO109=3, CO22=2, CO31=1.5, CO16=1.3),
             'MCARE': dict(CO97=1.5, CO50=1.5, CO151=1.5, CO197=.2, CO242=.1, CO22=1.5),
             'TRICARE': dict(CO197=1.5, CO22=2), 'COMM': {}}
ACTIONS = ['REBILLED_E', 'REBILLED_P', 'REBILLED_F', 'REPROCESSED', 'PENDING_RESOLUTION', 'CIP', 'AWAITING_EOB', 'WRITE_OFF',
           'APPEALED', 'RECONSIDERATION', 'RECORD_SUBMISSION', 'SECONDARY_BILLED', 'PATIENT_BILLED', 'PAID_AND_POSTED_CLOSED',
           'CHECK_RE_ISSUE_REQUESTED']
ACT_MAP = {
    'CO16': dict(REBILLED_E=.50, REBILLED_P=.08, REBILLED_F=.05, REPROCESSED=.10, PENDING_RESOLUTION=.12, CIP=.07, AWAITING_EOB=.05, WRITE_OFF=.03),
    'CO18': dict(WRITE_OFF=.45, PAID_AND_POSTED_CLOSED=.30, CIP=.10, PENDING_RESOLUTION=.10, REPROCESSED=.05),
    'OA18': dict(WRITE_OFF=.45, PAID_AND_POSTED_CLOSED=.30, CIP=.10, PENDING_RESOLUTION=.10, REPROCESSED=.05),
    'CO22': dict(SECONDARY_BILLED=.45, REBILLED_E=.20, PENDING_RESOLUTION=.15, PATIENT_BILLED=.10, CIP=.10),
    'CO27': dict(PATIENT_BILLED=.45, SECONDARY_BILLED=.20, WRITE_OFF=.20, PENDING_RESOLUTION=.15),
    'PR27': dict(PATIENT_BILLED=.60, SECONDARY_BILLED=.20, WRITE_OFF=.10, PENDING_RESOLUTION=.10),
    'CO29': dict(APPEALED=.35, WRITE_OFF=.45, RECONSIDERATION=.10, PENDING_RESOLUTION=.10),
    'CO31': dict(PATIENT_BILLED=.35, SECONDARY_BILLED=.15, REBILLED_E=.25, PENDING_RESOLUTION=.15, WRITE_OFF=.10),
    'CO50': dict(APPEALED=.45, RECORD_SUBMISSION=.25, RECONSIDERATION=.10, WRITE_OFF=.10, PENDING_RESOLUTION=.10),
    'CO197': dict(APPEALED=.30, RECORD_SUBMISSION=.15, RECONSIDERATION=.15, WRITE_OFF=.20, PENDING_RESOLUTION=.20),
    'CO204': dict(APPEALED=.25, PATIENT_BILLED=.30, WRITE_OFF=.25, PENDING_RESOLUTION=.20),
    'CO97': dict(REBILLED_E=.35, REPROCESSED=.15, WRITE_OFF=.30, PENDING_RESOLUTION=.10, APPEALED=.10),
    'CO11': dict(REBILLED_E=.50, REBILLED_P=.10, REPROCESSED=.15, PENDING_RESOLUTION=.15, APPEALED=.10),
    'CO4': dict(REBILLED_E=.60, REBILLED_P=.10, REPROCESSED=.15, PENDING_RESOLUTION=.15),
    'CO5': dict(REBILLED_E=.55, REBILLED_P=.10, REPROCESSED=.15, PENDING_RESOLUTION=.20),
    'CO151': dict(APPEALED=.35, RECORD_SUBMISSION=.30, WRITE_OFF=.20, PENDING_RESOLUTION=.15),
    'CO167': dict(APPEALED=.30, WRITE_OFF=.30, PATIENT_BILLED=.20, PENDING_RESOLUTION=.20),
    'CO252': dict(RECORD_SUBMISSION=.60, CIP=.15, PENDING_RESOLUTION=.15, REBILLED_F=.10),
    'CO109': dict(REBILLED_E=.40, REBILLED_P=.10, SECONDARY_BILLED=.15, PENDING_RESOLUTION=.20, CIP=.10, WRITE_OFF=.05),
    'CO242': dict(APPEALED=.30, PATIENT_BILLED=.20, WRITE_OFF=.30, PENDING_RESOLUTION=.20),
    'CO119': dict(PATIENT_BILLED=.45, WRITE_OFF=.30, APPEALED=.10, PENDING_RESOLUTION=.15),
    'CO96': dict(APPEALED=.30, PATIENT_BILLED=.30, WRITE_OFF=.25, PENDING_RESOLUTION=.15),
    'PR1': dict(PATIENT_BILLED=.80, SECONDARY_BILLED=.10, PAID_AND_POSTED_CLOSED=.10),
    'PR204': dict(PATIENT_BILLED=.50, WRITE_OFF=.20, APPEALED=.15, PENDING_RESOLUTION=.15),
    'CO45': dict(PAID_AND_POSTED_CLOSED=.20, WRITE_OFF=.50, REPROCESSED=.20, CHECK_RE_ISSUE_REQUESTED=.10),
    'CO24': dict(WRITE_OFF=.40, PENDING_RESOLUTION=.30, SECONDARY_BILLED=.15, CIP=.15),
}
BACKGROUND = dict(REBILLED_E=.25, PENDING_RESOLUTION=.20, CIP=.15, AWAITING_EOB=.10, WRITE_OFF=.15, APPEALED=.10, PATIENT_BILLED=.05)
ACT_MATRIX = np.zeros((len(CK), len(ACTIONS)))
for i, k in enumerate(CK):
    for a, w in ACT_MAP[k].items():
        ACT_MATRIX[i, ACTIONS.index(a)] += .9 * w
    for a, w in BACKGROUND.items():
        ACT_MATRIX[i, ACTIONS.index(a)] += .1 * w
    ACT_MATRIX[i, ACTIONS.index('CHECK_RE_ISSUE_REQUESTED')] += .003


def build_payers(rng):
    rows = []

    def add(name, ptype, pid, states, weight, parent):
        rows.append(dict(carrier_name=name, ptype=ptype, payer_id=pid, states=states, weight=weight, parent=parent))

    def pid_for(parent):
        return '%05d' % (abs(hash_str(parent)) % 100000)

    for brand, (prods, w, pid) in NATIONAL.items():
        pid = pid or pid_for(brand)
        shares = rng.dirichlet(np.ones(len(prods)) * 1.5)
        for p, s in zip(prods, shares):
            add(f'{brand} - {p}', 'COMM', pid, None, w * s * .45, brand)
            for st, sname in STATE_NAMES.items():  # state licensed entities -> cardinality
                add(f'{brand} of {sname} - {p}', 'COMM', pid, [st], w * s * rng.uniform(.4, 1.6) * .08, brand)
    for plan, (sts, pid) in BCBS.items():
        pid = pid or pid_for(plan)
        shares = rng.dirichlet(np.ones(len(BCBS_PRODUCTS)) * 1.2)
        for p, s in zip(BCBS_PRODUCTS, shares):
            add(f'{plan} - {p}', 'COMM', pid, sts, 9 * s, plan)
    for mac, sts in MACS.items():
        add(f'Medicare Part B - {mac}', 'MCARE', pid_for(mac), sts, 10, mac)
    for brand in MA_BRANDS:
        shares = rng.dirichlet(np.ones(3))
        for plan, s in zip(['HMO', 'PPO', 'Dual Eligible SNP'], shares):
            add(f'{brand} {plan}', 'MA', pid_for(brand), None, 2.5 * s * rng.uniform(.4, 2), brand)
    for st, name in MCAID_FFS.items():
        add(name, 'MCAID', pid_for(name), [st], 5, name)
        for t in MCAID_MCO:
            if rng.random() < .55:
                add(t.format(S=STATE_NAMES[st]), 'MCAID', pid_for(t), [st], rng.uniform(.5, 3.5), t)
    for pt, names in OTHER.items():
        for n in names:
            add(n, pt, pid_for(n), None, rng.uniform(.3, 1.5), n)
    df = pd.DataFrame(rows).drop_duplicates('carrier_name').reset_index(drop=True)
    lo = np.array([TYPE_RATE[t][0] for t in df.ptype])
    hi = np.array([TYPE_RATE[t][1] for t in df.ptype])
    df['rate'] = np.round(lo + (hi - lo) * rng.random(len(df)), 3)
    df['dr_mult'] = np.exp(rng.normal(0, .35, len(df)))
    return df


def hash_str(s):
    h = 5381
    for ch in s:
        h = (h * 33 + ord(ch)) & 0xFFFFFFFF
    return h


def jitter(key_a, key_b, lo=.95, hi=1.05):
    return lo + (hi - lo) * (hash_str(f'{key_a}|{key_b}') % 10000) / 10000


def sample_rows(w, rng):
    """w: (n, k) non-negative weights -> index sampled per row."""
    c = np.cumsum(w, axis=1)
    return (rng.random((len(w), 1)) * c[:, -1:] > c).sum(axis=1).clip(max=w.shape[1] - 1)


def generate_client(cid, cfg, payers, rng):
    n = cfg['n']
    states = [cfg['state']] + cfg['neighbours']
    # --- chargemaster: one fixed charge per CPT for this client
    codes = list(CPT)
    charge = {c: float(round(CPT[c][2] * cfg['charge_mult'] * jitter(cid, c, .96, 1.04))) for c in codes}
    # --- providers (NPI-like ids), each covering 2-4 groups
    pg = {g: [] for g in GROUPS}
    npis = []
    for _ in range(cfg['n_providers']):
        npi = '1' + ''.join(rng.choice(list('0123456789'), 9))
        npis.append(npi)
        for g in rng.choice(list(cfg['mix']), size=min(len(cfg['mix']), int(rng.integers(2, 5))), replace=False,
                            p=np.array(list(cfg['mix'].values())) / sum(cfg['mix'].values())):
            pg[g].append(npi)
    for g in GROUPS:
        if not pg[g]:
            pg[g] = [npis[int(rng.integers(len(npis)))]]
    # --- subscribers
    ns = max(n // cfg['n_sub_div'], 1000)
    age = np.clip(rng.normal(*cfg['age_mu'], ns), 0, 95).astype(int)
    sex = np.where(rng.random(ns) < .54, 'F', 'M')
    sstate = rng.choice(states, ns, p=[.86] + [.14 / len(cfg['neighbours'])] * len(cfg['neighbours']))
    tm = cfg['type_mix']
    ptypes = list(tm)
    sub_type = np.empty(ns, object)
    for i in range(ns):
        a = age[i]
        if a >= 65:
            p = dict(MCARE=.36, MA=.50, COMM=.10, MCAID=.02, TRICARE=.02)
        elif a < 18:
            p = dict(COMM=.58, MCAID=.36 if tm['MCAID'] < .3 else .52, TRICARE=.04, MCARE=.0)
        else:
            p = {t: tm[t] for t in ptypes}
            p['MCARE'] = .01
            p['MA'] = .0
        t = list(p)
        pr = np.array([p[x] for x in t])
        sub_type[i] = t[int(rng.choice(len(t), p=pr / pr.sum()))]
    sub_payer = np.empty(ns, int)
    ptype_arr = payers.ptype.values
    states_list = payers.states.values
    base_w = payers.weight.values
    for stt in states:
        match = np.array([1.0 if (s is None or stt in s) else (.03 if s is not None else 1) for s in states_list])
        for t in set(sub_type[sstate == stt]):
            idx = np.where((sub_type == t) & (sstate == stt))[0]
            w = base_w * match * (ptype_arr == t)
            sub_payer[idx] = rng.choice(len(payers), len(idx), p=w / w.sum())
    sub_ids = np.array(['%s%09d' % (rng.choice(list('ABCDEFGHJKLMNPRSTUVWXYZ')), rng.integers(0, 10**9)) for _ in range(ns)])
    sub_w = rng.gamma(1.2, 1, ns)
    # --- claims: subscriber, group, cpt
    si = rng.choice(ns, n, p=sub_w / sub_w.sum())
    gnames = list(cfg['mix'])
    gprob = np.array(list(cfg['mix'].values()))
    grp = rng.choice(gnames, n, p=gprob / gprob.sum())
    cpt = np.empty(n, object)
    for g in gnames:
        rows = np.where(grp == g)[0]
        gc = [c for c in codes if CPT[c][0] == g]
        wmat = np.ones((len(rows), len(gc)))
        for j, c in enumerate(gc):
            _, _, _, (amin, amax), sx, _, _ = CPT[c]
            ok = (age[si[rows]] >= amin) & (age[si[rows]] <= amax)
            if sx:
                ok &= sex[si[rows]] == sx
            wmat[:, j] = ok * (1.0 / (1 + .4 * j))
        dead = wmat.sum(axis=1) == 0
        if dead.any():  # no code in this group fits the patient -> reassign claim to an eligible subscriber
            elig = np.zeros(ns, bool)
            for c in gc:
                _, _, _, (amin, amax), sx, _, _ = CPT[c]
                elig |= (age >= amin) & (age <= amax) & ((sex == sx) if sx else True)
            if not elig.any():
                elig[:] = True
            we = sub_w * elig
            si[rows[dead]] = rng.choice(ns, int(dead.sum()), p=we / we.sum())
            for j, c in enumerate(gc):
                _, _, _, (amin, amax), sx, _, _ = CPT[c]
                ok = (age[si[rows[dead]]] >= amin) & (age[si[rows[dead]]] <= amax)
                if sx:
                    ok &= sex[si[rows[dead]]] == sx
                wmat[dead, j] = ok * (1.0 / (1 + .4 * j))
        cpt[rows] = np.array(gc)[sample_rows(wmat, rng)]
    # fallback for gender/age-impossible leftover is guarded above; set final attributes
    units = np.array([int(rng.choice(CPT[c][6])) for c in cpt])
    price = np.array([charge[c] for c in cpt])
    nat = np.array([CPT[c][2] for c in cpt], float)
    claim_amount = np.round(price * units, 2)
    pos = np.array([CPT[c][5] for c in cpt])
    dx = np.array([DX[g][int(rng.integers(len(DX[g])))] for g in grp])
    prov = np.array([pg[g][int(rng.integers(len(pg[g])))] for g in grp])
    pidx = sub_payer[si]
    ptype = ptype_arr[pidx]
    # --- dates
    span = (END - START).days
    sd = START + pd.to_timedelta(rng.integers(0, span + 1, n), unit='D')
    dow = sd.dayofweek.values
    office = ~np.isin(grp, ['ER', 'EM_HOSP', 'SURG'])
    shift = np.where(office & (dow == 5), -1, np.where(office & (dow == 6), 1, 0))
    sd = sd + pd.to_timedelta(shift, unit='D')
    lag = np.clip(rng.gamma(2.2, 2.5, n).astype(int) + 1, 1, 60)
    # --- denial
    amt_f = np.where(claim_amount > 1500, 1.25, np.where(claim_amount < 60, .8, 1.0))
    p_den = (np.array([TYPE_BASE[t] for t in ptype]) * payers.dr_mult.values[pidx] * cfg['denial_mult'] * DENIAL_SCALE *
             np.array([GROUP_FACTOR[g] for g in grp]) * amt_f).clip(.01, .6)
    denied = rng.random(n) < p_den
    di = np.where(denied)[0]
    W = np.tile(CBASE, (len(di), 1))
    for j, k in enumerate(CK):
        W[:, j] *= np.array([GRP_MULT.get(g, {}).get(k, 1) for g in grp[di]])
        W[:, j] *= np.array([TYPE_MULT[t].get(k, 1) for t in ptype[di]])
    W *= np.exp(np.random.default_rng(hash_str(cid)).normal(0, .5, (len(payers), len(CK))))[pidx[di]]
    big = claim_amount[di] > 1000
    for k in ('CO197', 'CO50'):
        W[:, CK.index(k)] *= np.where(big, 1.5, .8)
    ci = sample_rows(W, rng)
    ckey = np.array(CK)[ci]
    # --- data-driven consistency for specific reasons
    lag_d = lag.copy()
    m = ckey == 'CO29'
    lag_d[di[m]] = rng.integers(95, 400, m.sum())
    m = ckey == 'CO11'
    for r in di[m]:
        other = [g for g in DX if g != grp[r]]
        dx[r] = DX[other[int(rng.integers(len(other)))]][0]
    m = ckey == 'CO5'
    for r in di[m]:
        pos[r] = [p for p in POS_ALL if p != pos[r]][int(rng.integers(len(POS_ALL) - 1))]
    # duplicates: copy an earlier non-duplicate claim
    dup = di[np.isin(ckey, ['CO18', 'OA18'])]
    nondup = np.setdiff1d(np.arange(n), dup)
    src = rng.choice(nondup, len(dup))
    for arr in (si, cpt, dx, pos, units, claim_amount, prov, pidx, ptype, price, nat):
        arr[dup] = arr[src]
    sd = sd.copy()
    sd_vals = sd.values.copy()
    sd_vals[dup] = sd_vals[src]
    sd = pd.DatetimeIndex(sd_vals)
    lag_d[dup] = rng.integers(2, 25, len(dup))
    # --- amounts / outcomes
    pay_factor = payers.rate.values[pidx] * np.array([jitter(payers.carrier_name.values[p], c, .95, 1.05) for p, c in zip(pidx, cpt)])
    unit_allowed = np.minimum(np.round(nat * pay_factor, 2), price)  # fixed per (payer, CPT)
    allowed = np.round(unit_allowed * units, 2)
    pr = np.empty(n)
    for t in set(ptype):
        mm = ptype == t
        opts, probs = zip(*TYPE_PR[t])
        pr[mm] = rng.choice(opts, mm.sum(), p=np.array(probs) / sum(probs))
    paid = np.round(allowed * (1 - pr), 2)
    under = rng.random(n) < .04
    paid = np.where(under, np.round(paid * .85, 2), paid)
    status = np.where(denied, 'DENIED', 'PAID').astype(object)
    action = np.full(n, 'DEFAULT', object)
    reason = np.full(n, 'NONE', object)
    # for dup rows keep reason; denied rows -> zero allowed/paid
    allowed = np.where(denied, 0.0, allowed)
    paid = np.where(denied, 0.0, paid)
    # actions
    AM = ACT_MATRIX[ci].copy()
    for a, mlt in cfg['action_style'].items():
        AM[:, ACTIONS.index(a)] *= mlt
    ca = claim_amount[di]
    AM[:, ACTIONS.index('WRITE_OFF')] *= np.where(ca < 75, 3, 1)
    AM[:, ACTIONS.index('APPEALED')] *= np.where(ca > 1500, 1.5, 1)
    AM[:, ACTIONS.index('RECORD_SUBMISSION')] *= np.where(ca > 1500, 1.3, 1)
    pt_d = ptype[di]
    AM[:, ACTIONS.index('WRITE_OFF')] *= np.where(pt_d == 'MCAID', 1.3, 1)
    AM[:, ACTIONS.index('PATIENT_BILLED')] *= np.where(pt_d == 'MCAID', .5, 1)
    AM[:, ACTIONS.index('APPEALED')] *= np.where(np.isin(pt_d, ['AUTO', 'WC']), 1.3, 1)
    ai = sample_rows(AM, rng)
    action[di] = np.array(ACTIONS)[ai]
    reason[di] = [CARC[k][0] + CARC[k][1] for k in ckey]
    # paid claims carry no adjustment reason beyond informational -> keep 'NONE'? use PR/CO info codes for realism
    pi = np.where(~denied)[0]
    info = np.where(rng.random(len(pi)) < .55, 'CO45', np.where(rng.random(len(pi)) < .6, 'PR2', 'PR3'))
    reason[pi] = np.where(pr[pi] == 0, 'CO45', info)
    sub = pd.Timestamp
    submission = sd + pd.to_timedelta(lag_d, unit='D')
    dtp = np.where(ptype == 'MCARE', rng.normal(15, 2, n), np.where(ptype == 'MCAID', rng.normal(26, 9, n),
                   np.where(np.isin(ptype, ['WC', 'AUTO']), rng.normal(36, 12, n), rng.normal(21, 8, n))))
    dtp = np.where(denied, dtp * .6, dtp)
    dtp = np.clip(np.round(dtp), 3, 90).astype(int)
    processed = submission + pd.to_timedelta(dtp, unit='D')
    duration = np.where(grp == 'EM_HOSP', rng.integers(1, 7, n), np.where(np.isin(cpt, ['27447', '47562', '63030', '59400', '59510']),
                        rng.integers(1, 6, n), 1))
    cid_prefix = cid.split('_')[-1].upper()
    order = np.argsort(sd.values, kind='stable')
    df = pd.DataFrame(dict(
        client_id=cid, subscriber_id=sub_ids[si], payer_id=payers.payer_id.values[pidx], carrier_name=payers.carrier_name.values[pidx],
        provider_id=prov, procedure_code=cpt, diagnosis_code=dx, place_of_service=pos, claim_amount=claim_amount,
        allowed_amount=allowed, paid_amount=paid, service_date=sd.strftime('%Y-%m-%d'), submission_date=submission.strftime('%Y-%m-%d'),
        processed_date=processed.strftime('%Y-%m-%d'), subscriber_gender=sex[si], subscriber_age=age[si], subscriber_state=sstate[si],
        service_duration=duration, units=units, days_to_process=dtp, denial_status=status, denial_category=action, denial_reason=reason))
    df = df.iloc[order].reset_index(drop=True)
    df.insert(0, 'claim_id', [f'{cid_prefix}{i + 1:08d}' for i in range(len(df))])
    return df, charge


def store(df_all, payers_used, db_path):
    now = datetime.utcnow().isoformat(sep=' ')
    con = sqlite3.connect(db_path)
    cur = con.cursor()
    clients = df_all.client_id.unique().tolist()
    cur.execute('BEGIN')
    try:
        for c in clients:  # only our own synthetic clients, idempotent re-run
            cur.execute('DELETE FROM claims WHERE client_id=?', (c,))
            cur.execute('DELETE FROM carriers WHERE client_id=?', (c,))
        cols = ['claim_id', 'subscriber_id', 'payer_id', 'carrier_name', 'provider_id', 'procedure_code', 'diagnosis_code', 'place_of_service',
                'claim_amount', 'allowed_amount', 'paid_amount', 'service_date', 'submission_date', 'processed_date', 'subscriber_gender',
                'subscriber_age', 'subscriber_state', 'service_duration', 'units', 'days_to_process', 'denial_status', 'denial_category',
                'denial_reason', 'client_id']
        data = df_all[cols].astype(object).where(df_all[cols].notna(), None)
        rows = [tuple(r) + (now, now) for r in data.itertuples(index=False, name=None)]
        cur.executemany(f'INSERT INTO claims ({",".join(cols)},created_at,updated_at) VALUES ({",".join("?" * len(cols))},?,?)', rows)
        g = df_all.groupby(['client_id', 'payer_id', 'carrier_name']).agg(n=('claim_id', 'size'), dr=('denial_status', lambda s: float((s == 'DENIED').mean()))).reset_index()
        cur.executemany('INSERT INTO carriers (client_id,carrier_id,carrier_name,payer_id,avg_denial_rate,total_claims_processed,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)',
                        [(r.client_id, f'{r.client_id}_{r.payer_id}_{r.carrier_name}', r.carrier_name, r.payer_id, r.dr, int(r.n), now, now) for r in g.itertuples()])
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--seed', type=int, default=20260714)
    args = ap.parse_args()
    rng = np.random.default_rng(args.seed)
    payers = build_payers(rng)
    frames, charges = [], {}
    for cid, cfg in CLIENTS.items():
        df, ch = generate_client(cid, cfg, payers, np.random.default_rng(args.seed + hash_str(cid) % 1000))
        frames.append(df)
        charges[cid] = ch
        print(f'{cid}: {len(df):,} claims, denial rate {(df.denial_status == "DENIED").mean():.1%}, carriers {df.carrier_name.nunique()}')
    all_df = pd.concat(frames, ignore_index=True)
    REF_DIR.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([dict(code=k, group=v[0], descriptor=v[1], national_base_charge=v[2]) for k, v in CPT.items()]).to_csv(REF_DIR / 'cpt_catalog.csv', index=False)
    pd.DataFrame([dict(client_id=c, procedure_code=k, charge=v) for c, d in charges.items() for k, v in d.items()]).to_csv(REF_DIR / 'chargemaster_by_client.csv', index=False)
    pd.DataFrame([dict(reason=k, group=v[0], code=v[1], x12_description=v[3]) for k, v in CARC.items()]).to_csv(REF_DIR / 'carc_reference.csv', index=False)
    payers.drop(columns=['states']).to_csv(REF_DIR / 'payer_master.csv', index=False)
    if args.dry_run:
        return
    store(all_df, payers, DB_PATH)
    print('stored', len(all_df), 'rows in', DB_PATH)


if __name__ == '__main__':
    main()
