import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

export type GateSnapshot = {
  回执编号: string | null
  生效版本?: string | null
  生效时间?: string | null
  完整一组: { 最低置信度: number; 前两名分差: number }
  最低置信度: number
  前两名分差: number
}

export type GatePublishInput = {
  最低置信度?: string | number
  前两名分差?: string | number
  调整原因?: string
  负责人?: string
  生效版本?: string
  备注说明?: string
}

export async function loadEffectiveGate(): Promise<GateSnapshot & { 来源: string }> {
  const response = await request('/api/threshold/gate')
  if (!response.ok) throw new Error('门槛读取失败')
  return await response.json()
}

export async function publishGate(values: GatePublishInput): Promise<ActionResult> {
  const response = await request('/api/threshold/publish-gate', {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export type ReviewTicket = {
  复核单: EntryRow
  关联咨询?: string
  关联预测?: string
  原门槛回执: GateSnapshot | null
  复核单记录的门槛: {
    门槛回执编号: string | null
    最低置信度: number | string | null
    前两名分差: number | string | null
    判停分数: number | string | null
    备选分数: number | string | null
    分流结果: string
  }
  当前生效门槛: GateSnapshot
  重新判停: {
    分流结果: string
    门槛回执: string | null
    完整一组: { 最低置信度: number; 前两名分差: number }
    分差: number
  } | null
  人工复核状态: string
  已接手: boolean
}

export async function loadReviewTicket(id: number): Promise<ReviewTicket> {
  const response = await request(`/api/human_review/${id}/ticket`)
  if (!response.ok) throw new Error('复核单读取失败')
  return await response.json()
}
