export const IMPACT_CATEGORIES = ["safety", "financial", "operational", "privacy"] as const;
export type ImpactCategory = typeof IMPACT_CATEGORIES[number];
