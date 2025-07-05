import React, { useState, useEffect } from 'react';
import { useParams, Link } from 'react-router-dom';
import { ClaimDetail } from '../types';
import { getClaimDetailService } from '../services/claimService';

const ClaimDetailPage: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const [claim, setClaim] = useState<ClaimDetail | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const fetchClaim = async () => {
      if (!id) return;
      
      try {
        const data = await getClaimDetailService(id);
        setClaim(data);
      } catch (error) {
        console.error('Error fetching claim detail:', error);
      } finally {
        setLoading(false);
      }
    };

    fetchClaim();
  }, [id]);

  if (loading) {
    return <div className="loading">Loading claim details...</div>;
  }

  if (!claim) {
    return <div className="error">Claim not found</div>;
  }

  return (
    <div className="claim-detail">
      <Link to="/" className="back-link">← Back to Claims</Link>
      
      <h2>Claim Details</h2>
      
      <div className="claim-info">
        <div className="info-section">
          <h3>Basic Information</h3>
          <p><strong>Claim Number:</strong> {claim.claimNumber}</p>
          <p><strong>Patient Name:</strong> {claim.patientName}</p>
          <p><strong>Provider:</strong> {claim.provider}</p>
          <p><strong>Date of Service:</strong> {claim.dateOfService}</p>
          <p><strong>Amount:</strong> ${claim.amount.toFixed(2)}</p>
          <p><strong>Status:</strong> <span className={`status ${claim.status}`}>{claim.status}</span></p>
        </div>

        <div className="info-section">
          <h3>Processing Information</h3>
          <p><strong>Submitted Date:</strong> {claim.submittedDate}</p>
          {claim.processedDate && (
            <p><strong>Processed Date:</strong> {claim.processedDate}</p>
          )}
        </div>

        <div className="info-section">
          <h3>Description</h3>
          <p>{claim.description}</p>
        </div>

        {claim.notes && (
          <div className="info-section">
            <h3>Notes</h3>
            <p>{claim.notes}</p>
          </div>
        )}

        {claim.attachments && claim.attachments.length > 0 && (
          <div className="info-section">
            <h3>Attachments</h3>
            <ul>
              {claim.attachments.map((attachment, index) => (
                <li key={index}>{attachment}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
};

export default ClaimDetailPage;