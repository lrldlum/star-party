export const presets = ["Auto", "HaRGB", "Ha into L", "Ha into R + L", "HOO", "SHO", "LRGB", "RGB"];

export function recipe(name) {
  const line = target => ({source: "Ha", target, strength: 0.5, mode: "screen"});
  switch (name) {
    case "Auto": return {path: "auto", body: {}};
    case "HaRGB": return {path: "blend", body: line("R")};
    case "Ha into L": return {path: "blend", body: line("L")};
    case "Ha into R + L": return {path: "blend", body: {...line("R"), second: line("L")}};
    case "HOO": return {path: "palette", body: {name, ha_in_green: 0}};
    case "SHO": return {path: "palette", body: {name, weights: [1, 1, 1]}};
    case "RGB":
    case "LRGB": return {path: "combine", body: {weights: [1, 1, 1], luminance: name === "LRGB", strength: 1}};
    default: throw new Error("Choose a preset.");
  }
}

// The engine caps Ha at 60% of the green plane to preserve the HOO palette.
export function payload(config, scope) {
  const body = {...config.body, scope};
  if (body.name === "HOO") body.ha_in_green *= 0.6;
  return body;
}
