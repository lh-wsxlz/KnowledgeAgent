import { apiClient } from './http'
import type {
  IngestJob,
  JobDetail,
  KnowledgeDashboard,
  KnowledgeItem,
  KnowledgeList,
  KnowledgeListParams,
  KnowledgeType,
  KnowledgeTypeDeleteImpact,
  KnowledgeTypeSuggestion,
} from './types'

export async function listKnowledgeTypes(): Promise<KnowledgeType[]> {
  const { data } = await apiClient.get<KnowledgeType[]>('/knowledge/types')
  return data
}

export async function createKnowledgeType(payload: {
  name: string
  description?: string
}): Promise<KnowledgeType> {
  const { data } = await apiClient.post<KnowledgeType>('/knowledge/types', payload)
  return data
}

export async function mergeKnowledgeTypes(
  sourceId: number,
  targetId: number,
): Promise<KnowledgeType> {
  const { data } = await apiClient.post<KnowledgeType>('/knowledge/types/merge', {
    source_id: sourceId,
    target_id: targetId,
  })
  return data
}

export async function updateKnowledgeType(
  id: number,
  payload: { name?: string; description?: string },
): Promise<KnowledgeType> {
  const { data } = await apiClient.patch<KnowledgeType>(`/knowledge/types/${id}`, payload)
  return data
}

export async function deleteKnowledgeType(id: number): Promise<void> {
  await apiClient.delete(`/knowledge/types/${id}`)
}

export async function getKnowledgeTypeDeleteImpact(
  id: number,
): Promise<KnowledgeTypeDeleteImpact> {
  const { data } = await apiClient.get<KnowledgeTypeDeleteImpact>(
    `/knowledge/types/${id}/delete-impact`,
  )
  return data
}

export async function deleteKnowledgeTypeWithStrategy(
  id: number,
  payload: {
    knowledge_action: 'unclassify' | 'move'
    target_type_id?: number
  },
): Promise<void> {
  await apiClient.post(`/knowledge/types/${id}/delete`, payload)
}

export async function suggestKnowledgeTypeChanges(): Promise<
  KnowledgeTypeSuggestion[]
> {
  const { data } = await apiClient.post<{ suggestions: KnowledgeTypeSuggestion[] }>(
    '/knowledge/types/suggestions',
  )
  return data.suggestions
}

export async function ingestText(payload: {
  content: string
  title?: string
  tags?: string[]
  instruction?: string
}): Promise<IngestJob> {
  const { data } = await apiClient.post<IngestJob>('/knowledge/ingest/text', payload)
  return data
}

export async function ingestFile(payload: {
  file: File
  title?: string
  tags?: string[]
  instruction?: string
}): Promise<IngestJob> {
  const form = new FormData()
  form.append('file', payload.file)
  if (payload.title) form.append('title', payload.title)
  if (payload.tags?.length) form.append('tags', payload.tags.join(','))
  if (payload.instruction) form.append('instruction', payload.instruction)
  const { data } = await apiClient.post<IngestJob>('/knowledge/ingest/file', form)
  return data
}

export async function getIngestJob(jobId: number): Promise<JobDetail> {
  const { data } = await apiClient.get<JobDetail>(`/knowledge/jobs/${jobId}`)
  return data
}

export async function listActiveIngestJobs(): Promise<IngestJob[]> {
  const { data } = await apiClient.get<IngestJob[]>('/knowledge/jobs', {
    params: { active_only: true },
  })
  return data
}

export async function listReviewBatches(): Promise<IngestJob[]> {
  const { data } = await apiClient.get<IngestJob[]>('/knowledge/jobs', {
    params: { active_only: false, status_filter: 'pending_review' },
  })
  return data
}

export async function reviseIngestDrafts(
  jobId: number,
  instruction: string,
  knowledgeIds?: number[],
): Promise<IngestJob> {
  const { data } = await apiClient.post<IngestJob>(
    `/knowledge/jobs/${jobId}/revise`,
    { instruction, knowledge_ids: knowledgeIds },
  )
  return data
}

export async function approveIngestJob(jobId: number): Promise<IngestJob> {
  const { data } = await apiClient.post<IngestJob>(`/knowledge/jobs/${jobId}/approve`)
  return data
}

export async function deleteReviewDraft(
  jobId: number,
  knowledgeId: number,
): Promise<IngestJob> {
  const { data } = await apiClient.delete<IngestJob>(
    `/knowledge/jobs/${jobId}/drafts/${knowledgeId}`,
  )
  return data
}

export async function deleteReviewDrafts(
  jobId: number,
  knowledgeIds: number[],
): Promise<IngestJob> {
  const { data } = await apiClient.post<IngestJob>(
    `/knowledge/jobs/${jobId}/drafts/delete`,
    { knowledge_ids: knowledgeIds },
  )
  return data
}

export async function setReviewDraftsType(
  jobId: number,
  knowledgeIds: number[],
  typeId: number | null,
): Promise<KnowledgeItem[]> {
  const { data } = await apiClient.patch<KnowledgeItem[]>(
    `/knowledge/jobs/${jobId}/drafts/type`,
    { knowledge_ids: knowledgeIds, type_id: typeId },
  )
  return data
}

export async function approveReviewDrafts(
  jobId: number,
  knowledgeIds: number[],
): Promise<IngestJob> {
  const { data } = await apiClient.post<IngestJob>(
    `/knowledge/jobs/${jobId}/approve-selected`,
    { knowledge_ids: knowledgeIds },
  )
  return data
}

export async function listKnowledge(params: KnowledgeListParams = {}): Promise<KnowledgeList> {
  const { data } = await apiClient.get<KnowledgeList>('/knowledge', { params })
  return data
}

export async function getKnowledgeDashboard(): Promise<KnowledgeDashboard> {
  const { data } = await apiClient.get<KnowledgeDashboard>('/knowledge/dashboard')
  return data
}

export async function getKnowledge(knowledgeId: number): Promise<KnowledgeItem> {
  const { data } = await apiClient.get<KnowledgeItem>(`/knowledge/${knowledgeId}`)
  return data
}

export async function updateKnowledge(
  knowledgeId: number,
  payload: Partial<
    Pick<
      KnowledgeItem,
      | 'title'
      | 'content'
      | 'type_id'
      | 'content_format'
      | 'summary'
    >
  > & { tags?: string[] },
): Promise<KnowledgeItem> {
  const { data } = await apiClient.patch<KnowledgeItem>(`/knowledge/${knowledgeId}`, payload)
  return data
}

export async function deleteKnowledge(knowledgeId: number): Promise<void> {
  await apiClient.delete(`/knowledge/${knowledgeId}`)
}

export async function batchUpdateKnowledge(payload: {
  knowledge_ids: number[]
  action: 'set_type' | 'delete'
  type_id?: number | null
}): Promise<number> {
  const { data } = await apiClient.post<{ updated: number }>(
    '/knowledge/batch',
    payload,
  )
  return data.updated
}

export async function deleteKnowledgeQueryLink(linkId: number): Promise<void> {
  await apiClient.delete(`/knowledge/query-links/${linkId}`)
}

export async function listRelatedKnowledge(knowledgeId: number): Promise<KnowledgeItem[]> {
  const { data } = await apiClient.get<KnowledgeItem[]>(`/knowledge/${knowledgeId}/related`)
  return data
}

export function watchIngestJob(
  jobId: number,
  afterEventId: number,
  onEvent: (event: string, data: Record<string, unknown>) => void,
): EventSource {
  const source = new EventSource(
    `/api/knowledge/jobs/${jobId}/events?after_event_id=${afterEventId}`,
    { withCredentials: true },
  )
  for (const event of ['progress', 'chunks', 'ai_call', 'draft', 'completed', 'failed']) {
    source.addEventListener(event, (message) => {
      const data = JSON.parse((message as MessageEvent<string>).data) as Record<string, unknown>
      onEvent(event, data)
    })
  }
  return source
}
