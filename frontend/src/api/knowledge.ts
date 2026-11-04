import { apiClient } from './http'
import type {
  Category,
  IngestJob,
  JobDetail,
  KnowledgeItem,
  KnowledgeList,
  KnowledgeListParams,
  KnowledgeType,
} from './types'

export async function listCategories(): Promise<Category[]> {
  const { data } = await apiClient.get<Category[]>('/knowledge/categories')
  return data
}

export async function createCategory(name: string): Promise<Category> {
  const { data } = await apiClient.post<Category>('/knowledge/categories', { name })
  return data
}

export async function listKnowledgeTypes(): Promise<KnowledgeType[]> {
  const { data } = await apiClient.get<KnowledgeType[]>('/knowledge/types')
  return data
}

export async function createKnowledgeType(name: string): Promise<KnowledgeType> {
  const { data } = await apiClient.post<KnowledgeType>('/knowledge/types', { name })
  return data
}

export async function ingestText(payload: {
  content: string
  title?: string
  category_id?: number
  instruction?: string
}): Promise<IngestJob> {
  const { data } = await apiClient.post<IngestJob>('/knowledge/ingest/text', payload)
  return data
}

export async function ingestFile(payload: {
  file: File
  title?: string
  categoryId?: number
  instruction?: string
}): Promise<IngestJob> {
  const form = new FormData()
  form.append('file', payload.file)
  if (payload.title) form.append('title', payload.title)
  if (payload.categoryId) form.append('category_id', String(payload.categoryId))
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

export async function listKnowledge(params: KnowledgeListParams = {}): Promise<KnowledgeList> {
  const { data } = await apiClient.get<KnowledgeList>('/knowledge', { params })
  return data
}

export async function getKnowledge(knowledgeId: number): Promise<KnowledgeItem> {
  const { data } = await apiClient.get<KnowledgeItem>(`/knowledge/${knowledgeId}`)
  return data
}

export async function updateKnowledge(
  knowledgeId: number,
  payload: Partial<Pick<KnowledgeItem, 'title' | 'content' | 'category_id' | 'type_id'>>,
): Promise<KnowledgeItem> {
  const { data } = await apiClient.patch<KnowledgeItem>(`/knowledge/${knowledgeId}`, payload)
  return data
}

export async function deleteKnowledge(knowledgeId: number): Promise<void> {
  await apiClient.delete(`/knowledge/${knowledgeId}`)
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
  for (const event of ['progress', 'chunks', 'draft', 'completed', 'failed']) {
    source.addEventListener(event, (message) => {
      const data = JSON.parse((message as MessageEvent<string>).data) as Record<string, unknown>
      onEvent(event, data)
    })
  }
  return source
}
