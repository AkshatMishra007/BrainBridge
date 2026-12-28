import type { Metadata } from 'next';
import { AuthForm } from '@/components/auth-form';

export const metadata: Metadata = { referrer: 'no-referrer' };

export default function VerifyPage() {
  return <AuthForm mode="verify" />;
}
