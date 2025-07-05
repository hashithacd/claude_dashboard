import React, { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import { Claim } from '../types';
import { getClaimsService } from '../services/claimService';

const ClaimList: React.FC = () => {
  const [claims, setClaims] = useState<Claim[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const fetchClaims = async () => {
      try {
        const data = await getClaimsService();
        setClaims(data);
      } catch (error) {
        console.error('Error fetching claims:', error);
      } finally {
        setLoading(false);
      }
    };

    fetchClaims();
  }, []);

  if (loading) {
    return <div className="loading">Loading claims...</div>;
  }

  return (
    <div className="claim-list">
      <h2>Claims</h2>
      <div className="claims-grid">
        {claims.map((claim) => (
          <Link key={claim.id} to={`/claim/${claim.id}`} className="claim-card">
            <h3>{claim.claimNumber}</h3>
            <p><strong>Patient:</strong> {claim.patientName}</p>
            <p><strong>Date:</strong> {claim.dateOfService}</p>
            <p><strong>Amount:</strong> ${claim.amount.toFixed(2)}</p>
            <p><strong>Status:</strong> <span className={`status ${claim.status}`}>{claim.status}</span></p>
          </Link>
        ))}
      </div>
    </div>
  );
};

export default ClaimList;