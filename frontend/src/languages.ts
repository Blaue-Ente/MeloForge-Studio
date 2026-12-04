// Song languages (same list as SongLanguage in backend/app/schemas.py).
export type SongLanguage = "bg" | "en" | "sr" | "hr" | "el" | "ro" | "tr";

export const SONG_LANGUAGES: { id: SongLanguage; label: string }[] = [
  { id: "bg", label: "Български" },
  { id: "en", label: "English" },
  { id: "sr", label: "Srpski" },
  { id: "hr", label: "Hrvatski" },
  { id: "el", label: "Ελληνικά" },
  { id: "ro", label: "Română" },
  { id: "tr", label: "Türkçe" },
];

// The female voice's language in a duet: "" = the song language. Sent only for a duet.
export function duetLanguageFields(duet: boolean, duetLanguage: SongLanguage | ""): { duet: boolean; duet_language?: SongLanguage } {
  return duet && duetLanguage ? { duet, duet_language: duetLanguage } : { duet };
}
