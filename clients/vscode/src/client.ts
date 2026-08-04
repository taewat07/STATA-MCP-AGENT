export interface RunView {
  run_id: string;
  run_name: string;
  status: string;
  created_at: string;
  actor_type: string;
  actor_client: string;
}

export interface RunCreateRequest {
  run_name: string;
  dofile_content: string;
  intent: string;
}

export type FetchLike = typeof fetch;

export class StataMcpClient {
  private readonly baseUrl: URL;

  constructor(url: string, private readonly token: string, private readonly fetcher: FetchLike = fetch) {
    this.baseUrl = new URL(url);
    if (this.baseUrl.protocol !== 'http:' || this.baseUrl.hostname !== '127.0.0.1') {
      throw new Error('STATA-MCP dashboard URL must use http://127.0.0.1');
    }
    if (!token) throw new Error('STATA-MCP bearer token is required');
  }

  private async request(path: string, init: RequestInit = {}): Promise<unknown> {
    const response = await this.fetcher(new URL(path, this.baseUrl), {
      ...init,
      headers: {Authorization: `Bearer ${this.token}`, 'Content-Type': 'application/json', ...init.headers},
    });
    const body: unknown = await response.json();
    if (!response.ok) throw new Error(`STATA-MCP request failed (${response.status})`);
    return body;
  }

  async runs(): Promise<RunView[]> {
    const body = await this.request('/api/runs') as {runs: RunView[]};
    return body.runs;
  }

  async prepare(input: RunCreateRequest): Promise<string> {
    const body = await this.request('/api/runs', {method: 'POST', body: JSON.stringify(input)}) as {run: {run_id: string}};
    return body.run.run_id;
  }
}
