export type Artwork = {id: string; title_zh: string; title_en: string; category: string; image_url: string; creator: string; color: string; rights: string; orientation: string; description: string; is_favorite: boolean; source: string; width: number; height: number; created_at: number; version: number; checksum: string;media_type:'image'|'video';duration_seconds:number};
export type Device = {id: string; name: string; model: string; is_bound: boolean; is_online: boolean; orientation: string; last_seen: number | null; current_artwork_id: string | null; group_name: string; firmware: string; lan_ip: string;capabilities:string[]};
export type Command = {id: string; device_id: string; status: string; created_at: number; attempts: number; error: string | null};
export type Playlist = {id: string; name: string; artwork_ids: string[]; interval_seconds: number; matte_style: string; version: number; updated_at: number};
export type BatchResult = {results: {device_id: string; status: string; command_id?: string; error?: string}[]};
export type ScreenGroup={id:string;name:string;rows:number;columns:number;cell_width:number;cell_height:number;gap_x:number;gap_y:number;device_ids:string[];version:number;updated_at:number};
export type SceneAssignment={position:number;artwork_ids:string[]};
export type ScreenScene={id:string;name:string;group_id:string;group_version:number;mode:'mapped'|'span';assignments:SceneAssignment[];source_artwork_id:string|null;fit:'cover'|'contain';interval_seconds:number;matte_style:string;version:number;updated_at:number};
export type WallDeployment={id:string;scene_id:string|null;state:string;activate_at:number|null;created_at:number;error:string|null;snapshot:{group:ScreenGroup;scene:ScreenScene};targets:{command_id:string;device_id:string;status:string;attempts:number;error:string|null}[]};
export const categories = ['all', 'avant_garde', 'illustration', 'photography', 'guofeng', 'kids_doodle', 'antiques', 'motion'];
export class ApiError extends Error {
  constructor(message: string, public status: number, public fields: string[] = []) {super(message);}
}
export async function api<T>(path: string, data?: unknown, method = 'POST'): Promise<T> {
  const response = await fetch(path, data === undefined ? {cache: 'no-store'} : {method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)});
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const detail: unknown = body?.detail;
    const fields = Array.isArray(detail) ? detail.flatMap(issue => {
      const field = issue?.loc?.[1];
      return typeof field === 'string' ? [field] : [];
    }) : [];
    throw new ApiError(typeof detail === 'string' ? detail : 'validationError', response.status, fields);
  }
  return response.json();
}
export async function uploadArtwork(file: Blob, metadata: Record<string, string>): Promise<Artwork> {
  const response = await fetch(`/api/artworks/upload?${new URLSearchParams(metadata)}`, {method:'POST', headers:{'Content-Type':file.type || 'application/octet-stream'}, body:file});
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(typeof body.detail === 'string' ? body.detail : 'requestError', response.status);
  return body;
}
export const errorKey = (error: unknown) => error instanceof Error ? error.message : 'requestError';
