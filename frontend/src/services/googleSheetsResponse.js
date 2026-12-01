// HTTP/2 responses can have an empty statusText. Numeric status is authoritative.
export function assertGoogleSheetsResponse(response, action) {
  const status = response?.status;
  if (typeof status !== "number" || status < 200 || status >= 300) {
    throw new Error(`Failed to ${action}: HTTP ${status ?? "unknown"}`);
  }
  const data = response.data;
  if (data && typeof data === "object" && !Array.isArray(data) && data.error) {
    throw new Error(String(data.error));
  }
  return data;
}
