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

export async function getFiling(company: string, year: string): Promise<string> {
    const file = path.join(DOCS_DIR, company, `${year}-10K.md`);
    return await fs.readFile(file, "utf8");
}