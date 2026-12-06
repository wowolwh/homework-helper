/** 孩子端接口调用集合（严格对应 T2.1 契约）。 */

import { getJson, postJson } from './http'
import type { HomeworkItem, KidHomeworkList } from './types'

/** 平板首次配对：Token 校验通过后由后端种入 365 天 `hh_session`(kid) Cookie。 */
export function activateKid(token: string): Promise<{ authenticated: boolean; role: string }> {
  return postJson('/auth/kid/activate', { token })
}

/** 今日有效作业看板（含四态统计与 `latest_updated_at` 轮询锚点）。 */
export function fetchKidHomeworks(): Promise<KidHomeworkList> {
  return getJson<KidHomeworkList>('/kid/homeworks')
}

/** 孩子点“我做完啦”：`pending` / `rework` → `waiting_confirm`。 */
export function markHomeworkDone(itemId: number): Promise<HomeworkItem> {
  return postJson<HomeworkItem>(`/kid/homeworks/${itemId}/mark-done`)
}

/** 孩子误点撤回：`waiting_confirm` → `pending`。 */
export function unmarkHomework(itemId: number): Promise<HomeworkItem> {
  return postJson<HomeworkItem>(`/kid/homeworks/${itemId}/unmark`)
}
