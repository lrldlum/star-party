export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function readDetail(res) {
  try {
    const body = await res.json();
    if (body && typeof body.detail === "string" && body.detail) {
      return body.detail;
    }
  } catch {
    /* The host answered with an empty or non-JSON error body. */
  }
  return "Something went wrong.";
}

export async function request(method, path, body, extra) {
  const options = {
    method,
    credentials: "same-origin",
  };
  if (extra && extra.signal) {
    options.signal = extra.signal;
  }
  if (body !== undefined) {
    options.headers = { "content-type": "application/json" };
    options.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(path, options);
  } catch {
    throw new ApiError("The host did not answer.", 0);
  }
  if (!res.ok) {
    throw new ApiError(await readDetail(res), res.status);
  }
  if (res.status === 204) {
    return null;
  }
  return res.json();
}

export function getJson(path) {
  return request("GET", path);
}

export function postJson(path, body) {
  return request("POST", path, body === undefined ? {} : body);
}

export function putJson(path, body) {
  return request("PUT", path, body);
}

export function deleteJson(path) {
  return request("DELETE", path);
}

export async function fetchQr(text) {
  const path = `/host/api/qr?text=${encodeURIComponent(text)}`;
  let res;
  try {
    res = await fetch(path, { credentials: "same-origin" });
  } catch {
    throw new ApiError("The host did not answer.", 0);
  }
  if (!res.ok) {
    throw new ApiError(await readDetail(res), res.status);
  }
  return res.blob();
}
