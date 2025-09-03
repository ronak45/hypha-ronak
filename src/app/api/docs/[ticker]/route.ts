import { NextResponse } from "next/server";
import { listFilingsForCompany } from "@/lib/filings";

export async function GET(
    request: Request,
    { params }: { params: Promise<{ ticker: string }> }
) {
    const { ticker } = await params;
    const filings = await listFilingsForCompany(ticker);
    return NextResponse.json({ filings });
}