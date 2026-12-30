export const message = (error: unknown) =>
  error instanceof Error ? error.message : "Please try again.";

export async function api(route: string, body?: unknown) {
  const form = body instanceof FormData;
  const response = await fetch(
    "/api/" + route,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: form
            ? { "X-Atlas": "1" }
            : { "Content-Type": "application/json", "X-Atlas": "1" },
          body: form ? body : JSON.stringify(body),
        },
  );
  const result = await response.json();
  if (!response.ok) throw Error(result.detail || "Request failed.");
  return result;
}
