// What an avatar draws: the picture, else the icon (only a name of the set), else the initial.
export function face({ name = "", icon = "", initial = "", url = "" }, icons, failedUrl = "") {
  if (url && url !== failedUrl) return { kind: "image", value: url };
  if (icon && Object.hasOwn(icons, icon)) return { kind: "icon", value: icons[icon] };
  return { kind: "initial", value: initial || (String(name).match(/[\p{L}\p{N}]/u)?.[0] || "?").toUpperCase() };
}
