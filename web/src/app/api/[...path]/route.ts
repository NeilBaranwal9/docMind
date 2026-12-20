import { NextRequest } from "next/server";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

function getGatewayBaseUrl(): string {
  return (
    process.env.INTERNAL_GATEWAY_URL ||
    process.env.NEXT_PUBLIC_GATEWAY_URL ||
    "http://127.0.0.1:8080"
  ).replace(/\/+$/, "");
}

async function proxyRequest(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
): Promise<Response> {
  const { path } = await context.params;
  const targetUrl = `${getGatewayBaseUrl()}/api/${path.join("/")}${request.nextUrl.search}`;

  const headers = new Headers();
  const forwardHeaders = [
    "authorization",
    "content-type",
    "x-docmind-bypass-cache",
    "x-request-id",
    "accept",
  ];
  for (const name of forwardHeaders) {
    const val = request.headers.get(name);
    if (val) {
      headers.set(name, val);
    }
  }

  let body: ArrayBuffer | undefined;
  if (request.method !== "GET" && request.method !== "HEAD") {
    body = await request.arrayBuffer();
  }

  const upstream = await fetch(targetUrl, {
    method: request.method,
    headers,
    body,
    cache: "no-store",
  });

  const respHeaders = new Headers();
  for (const name of ["content-type", "content-disposition", "x-request-id", "cache-control"]) {
    const val = upstream.headers.get(name);
    if (val) {
      respHeaders.set(name, val);
    }
  }

  return new Response(upstream.body, {
    status: upstream.status,
    statusText: upstream.statusText,
    headers: respHeaders,
  });
}

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
): Promise<Response> {
  return proxyRequest(request, context);
}

export async function POST(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
): Promise<Response> {
  return proxyRequest(request, context);
}

export async function PUT(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
): Promise<Response> {
  return proxyRequest(request, context);
}

export async function DELETE(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
): Promise<Response> {
  return proxyRequest(request, context);
}
