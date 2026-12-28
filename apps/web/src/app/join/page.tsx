import type { Metadata } from 'next';
import { JoinForm } from '@/components/account-forms';

export const metadata: Metadata = { referrer: 'no-referrer' };

export default function JoinPage() {
  return <JoinForm />;
}
