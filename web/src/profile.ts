import { useQuery } from '@tanstack/react-query'
import { api, type Profile } from './api'

/** What the firm calls things, and which fields, item types and parts it has (its profile.toml, via GET
 * /api/profile). Loaded once; the app waits for it before rendering, so components can rely on it being there. */
export function useProfile(): Profile | undefined {
  return useQuery({ queryKey: ['profile'], queryFn: api.profile, staleTime: Infinity }).data
}

/** The public demo (DEMO_MODE): an anonymous visitor at a made-up firm. */
export function useDemo(): boolean {
  return !!useQuery({ queryKey: ['me'], queryFn: api.me, staleTime: Infinity }).data?.demo
}

export function itemLabel(profile: Profile | undefined, key: string): string {
  return profile?.items.find((i) => i.key === key)?.label ?? key
}
