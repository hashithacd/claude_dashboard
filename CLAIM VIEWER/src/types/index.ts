export interface Claim {
  id: string;
  claimNumber: string;
  patientName: string;
  dateOfService: string;
  amount: number;
  status: 'pending' | 'approved' | 'denied' | 'processing';
  provider: string;
  description: string;
}

export interface ClaimDetail extends Claim {
  submittedDate: string;
  processedDate?: string;
  notes?: string;
  attachments?: string[];
}