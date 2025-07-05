import axios from 'axios';
import { Claim, ClaimDetail } from '../types';

const API_BASE_URL = process.env.REACT_APP_API_URL || 'http://localhost:3001/api';

export const getClaimsService = async (): Promise<Claim[]> => {
  try {
    const response = await axios.get(`${API_BASE_URL}/claims`);
    return response.data;
  } catch (error) {
    console.error('Error fetching claims:', error);
    return getMockClaims();
  }
};

export const getClaimDetailService = async (id: string): Promise<ClaimDetail> => {
  try {
    const response = await axios.get(`${API_BASE_URL}/claims/${id}`);
    return response.data;
  } catch (error) {
    console.error('Error fetching claim detail:', error);
    return getMockClaimDetail(id);
  }
};

const getMockClaims = (): Claim[] => {
  return [
    {
      id: '1',
      claimNumber: 'CLM-2024-001',
      patientName: 'John Doe',
      dateOfService: '2024-01-15',
      amount: 1250.00,
      status: 'approved',
      provider: 'General Hospital',
      description: 'Routine check-up and blood work'
    },
    {
      id: '2',
      claimNumber: 'CLM-2024-002',
      patientName: 'Jane Smith',
      dateOfService: '2024-01-20',
      amount: 850.00,
      status: 'pending',
      provider: 'City Medical Center',
      description: 'X-ray examination'
    },
    {
      id: '3',
      claimNumber: 'CLM-2024-003',
      patientName: 'Bob Johnson',
      dateOfService: '2024-01-25',
      amount: 2100.00,
      status: 'denied',
      provider: 'Specialist Clinic',
      description: 'MRI scan and consultation'
    }
  ];
};

const getMockClaimDetail = (id: string): ClaimDetail => {
  const mockClaims = getMockClaims();
  const baseClaim = mockClaims.find(claim => claim.id === id) || mockClaims[0];
  
  return {
    ...baseClaim,
    submittedDate: '2024-01-10',
    processedDate: baseClaim.status !== 'pending' ? '2024-01-18' : undefined,
    notes: baseClaim.status === 'denied' ? 'Claim denied due to insufficient documentation' : undefined,
    attachments: ['medical-report.pdf', 'insurance-card.jpg']
  };
};