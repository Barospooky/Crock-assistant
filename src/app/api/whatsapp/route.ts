export async function POST() {
  return Response.json(
    {
      error:
        "Live WhatsApp is disabled. A provider-specific authenticity verifier and a verified test from the exact group are required before enabling this endpoint.",
    },
    { status: 503 },
  );
}
