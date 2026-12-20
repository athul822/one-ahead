export type ScreenMode = "booting" | "not_found" | "landing" | "auth" | "dashboard";
export type FilterTab = "all" | "active" | "archived";
export type SessionMode = "cookie" | "b64";
export type PostStatus = "done" | "failed" | "invalid_id" | "skipped";

export interface MediaItem {
  pk: string;
  id: string;
  code: string;
  media_type: number;
  product_type: string;
  thumbnail_url: string | null;
  caption: string;
  taken_at: string;
  like_count: number;
  comment_count: number;
  archived: boolean;
  permalink: string;
}

export interface PostsResponse {
  items: MediaItem[];
  next_cursor: string;
  aborted: boolean;
  abort_reason: string | null;
  error: string | null;
}

export interface PostResult {
  id: string;
  status: PostStatus;
  error: string | null;
}

export interface UnarchiveResponse {
  results: PostResult[];
  aborted: boolean;
  abort_reason: string | null;
}

export interface Folder {
  id: string;
  name: string;
  created_at: string;
}

export interface FoldersState {
  folders: Folder[];
  assignments: Record<string, string>;
  posts_meta: Record<string, MediaItem>;
  folder_orders: Record<string, string[]>;
  alphabet_folder_ids: string[];
  persistent: boolean;
}

export interface SessionUpdateResponse {
  ok: boolean;
  storage: string;
  username: string | null;
}

export interface ErrorBannerState {
  message: string;
  includeSessionBtn: boolean;
}
