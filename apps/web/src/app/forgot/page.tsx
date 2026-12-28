import type { Metadata } from 'next';
import { ForgotForm } from '@/components/account-forms';

export const metadata: Metadata = { referrer: 'no-referrer' };

export default function ForgotPage() {
  return <ForgotForm />;
}
