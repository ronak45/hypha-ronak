export type DocSelection = {
  ticker: string;
  year: number;
  formType?: string; // default 10-K
};

export type DocEntry = {
  ticker: string;
  year: number;
  formType: string;
};

export type QueryScopeMode = "all" | "selected";

export type QueryRequest = {
  query: string;
  top_k?: number;
  neighbor_window?: number;
  docs: DocSelection[];
  mode?: QueryScopeMode; // all => ignore docs; selected => use up to max_docs
  max_docs?: number; // when mode === "selected", consider only the first N docs
};

export type ChatMessage = {
  role: "user" | "assistant";
  content: string;
  timestamp: string;
  sources?: Array<{
    id: string;
    ticker?: string | null;
    year?: number | null;
    section_path?: string | null;
  }> | null;
};

export type ChatRequest = {
  query: string;
  conversation_id?: string;
  top_k?: number;
  neighbor_window?: number;
  docs?: DocSelection[];
  mode?: QueryScopeMode;
  max_docs?: number;
};

export type ChunkOut = {
  id: string;
  document_id: string;
  chunk_index: number;
  section_path?: string | null;
  section_seq?: number | null;
  item?: string | null;
  is_table: boolean;
  content: string;
  tokens?: number | null;
  distance?: number | null;
  ticker?: string | null;
  company_name?: string | null;
  form_type?: string | null;
  year?: number | null;
  source_path?: string | null;
  language?: string | null;
};

export type QueryResponse = {
  results: ChunkOut[];
};

export type ChatResponse = {
  answer: string;
  sources: ChunkOut[];
  trace_id?: string | null;
  conversation_id: string;
  message_id: string;
};

export type Conversation = {
  conversation_id: string;
  created_at: string;
  messages: ChatMessage[];
};


