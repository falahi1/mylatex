/** The free fonts shipped inside the interface (spec 4.3): always there, so never checked. */
export const BUNDLED_FONTS = new Set([
  "IBM Plex Sans",
  "Source Sans 3",
  "Atkinson Hyperlegible Next",
  "Inter",
  "IBM Plex Mono",
  "JetBrains Mono",
  "Source Code Pro",
]);

const SAMPLE = "mmmmmmmmmmlli1WQ@#";
const GENERICS = ["monospace", "serif"] as const;

/**
 * Whether Windows has a font of this name: text drawn in it, falling back to a generic family, measures differently
 * from the generic family alone. Two generics, so a font as wide as one of them is still found.
 */
export function isFontAvailable(name: string): boolean {
  const ctx = document.createElement("canvas").getContext("2d");
  if (!ctx) return true; // can't tell: don't refuse the user's choice
  const safe = name.split('"').join("").split("\\").join("");
  return GENERICS.some((generic) => {
    ctx.font = `72px ${generic}`;
    const fallback = ctx.measureText(SAMPLE).width;
    ctx.font = `72px "${safe}", ${generic}`;
    return ctx.measureText(SAMPLE).width !== fallback;
  });
}
