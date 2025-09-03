import { promises as fs } from "fs";
import path from "path";

const DOCS_DIR = path.join(process.cwd(), "docs");

export async function listCompanies(): Promise<string[]> {
    return (await fs.readdir(DOCS_DIR, { withFileTypes: true }))
        .filter(d => d.isDirectory())
        .map(dir => dir.name);
}

export async function listFilingsForCompany(company: string): Promise<string[]> {
    const dir = path.join(DOCS_DIR, company);
    return await fs.readdir(dir);
}

export async function listFilings(): Promise<Record<string, string[]>> {
    const companies = await listCompanies();
    const filings = await Promise.all(companies.map(async (company) => {
        const filingsForCompany = await listFilingsForCompany(company);
        return { [company]: filingsForCompany };
    }));
    return filings.reduce((acc, curr) => ({ ...acc, ...curr }), {});
}

export async function getFiling(company: string, year: string, formType: string = "10K"): Promise<string> {
    const file = path.join(DOCS_DIR, company, `${year}-${formType}.md`);
    return await fs.readFile(file, "utf8");
}

export type FlatDoc = { ticker: string; year: number; formType: string; title: string };

export async function listAllDocsFlat(): Promise<FlatDoc[]> {
    const tickers = await listCompanies();
    const out: FlatDoc[] = [];
    for (const t of tickers) {
        const files = await listFilingsForCompany(t);
        for (const f of files) {
            const m = f.match(/^(\d{4})-(10K|10-K)\.md$/i);
            if (!m) continue;
            const year = Number(m[1]);
            const formType = m[2].toUpperCase();
            out.push({ ticker: t.toUpperCase(), year, formType, title: `${t.toUpperCase()} ${year} ${formType}` });
        }
    }
    // sort by ticker asc, year desc
    out.sort((a,b) => a.ticker.localeCompare(b.ticker) || b.year - a.year);
    return out;
}