import type { Metadata } from 'next';
import { ResetForm } from '@/components/account-forms';

export const metadata: Metadata = { referrer: 'no-referrer' };

export default function ResetPage() {
  return <ResetForm />;
}
