'use client';

import React from 'react';
import { useRouter } from 'next/navigation';
import { PageHeader } from '@/components/common';
import { KnowledgeForm } from '@/components/knowledge-form';
import { useCreateKnowledge } from '@/hooks/use-api';

export default function NewKnowledgePage() {
  const router = useRouter();
  const create = useCreateKnowledge();
  return (
    <div className="max-w-3xl">
      <PageHeader eyebrow="Knowledge capture" title="Write it down." description="For knowledge you already have in words. An interview is better when you are not sure what a successor needs to hear." />
      <div className="card-pop rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-6">
        <KnowledgeForm
          pending={create.isPending}
          error={create.error?.message}
          onCancel={() => router.push('/knowledge')}
          onSave={(data, submit) => create.mutate({ ...data, submit }, { onSuccess: (k) => router.push(`/knowledge/${k.id}`) })}
        />
      </div>
    </div>
  );
}
