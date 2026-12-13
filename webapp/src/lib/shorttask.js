// PC privilege cards show the why first and the task shortened (the full task opens below)
export const shortTask = (t = "", limit = 200) => t.length <= limit ? t : t.slice(0, limit - 1).trimEnd() + "…";
