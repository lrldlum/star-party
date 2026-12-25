import React from "react";

export function Image(props) {
  const source = props.source;
  const src = typeof source === "string" ? source
    : source && typeof source === "object" ? source.uri || source.default || ""
    : "";
  return React.createElement("img", {
    src,
    alt: "",
    style: { width: "100%", height: "100%", objectFit: props.contentFit || "cover", ...(props.style || {}) },
  });
}
