// Typed calls to the EVO API. The types come from the API's
// OpenAPI schema (npm run gen:api writes schema.d.ts; CI checks it is current).
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import type { components } from "./schema";

export type S = components["schemas"];

export type Params = Record<string, string | number | boolean | null | undefined>;

export class ApiError extends Error {
  constructor(
    public status: number,
    public detail: string,
  ) {
    super(detail);
  }
}

export function apiUrl(path: string, params: Params = {}): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  }
  const qs = q.toString();
  return qs ? `${path}?${qs}` : path;
}

export async function getJson<T>(path: string, params: Params = {}): Promise<T> {
  const res = await fetch(apiUrl(path, params));
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      // not JSON: keep the status text
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

/** A GET request, cached and refreshed by TanStack Query. Old data stays on
 * screen while new data loads, so a refresh never loses the user's place. */
export function useApi<T>(path: string | null, params: Params = {}) {
  return useQuery<T, Error>({
    queryKey: [path, params],
    queryFn: () => getJson<T>(path!, params),
    enabled: path !== null,
    placeholderData: keepPreviousData,
  });
}
