import assert from 'node:assert/strict';
import {test} from 'node:test';
import {StataMcpClient} from '../client';

test('rejects remote dashboard URLs', () => {
  assert.throws(() => new StataMcpClient('http://192.168.1.5:8765', 'secret'), /127\.0\.0\.1/);
});

test('reads canonical runs with bearer authentication', async () => {
  let authorization = '';
  const fakeFetch = async (_input: URL | RequestInfo, init?: RequestInit): Promise<Response> => {
    authorization = new Headers(init?.headers).get('authorization') ?? '';
    return new Response(JSON.stringify({runs: [{run_id: '7', run_name: 'baseline', status: 'prepared'}]}), {status: 200});
  };
  const runs = await new StataMcpClient('http://127.0.0.1:8765', 'short-token', fakeFetch).runs();
  assert.equal(authorization, 'Bearer short-token');
  assert.equal(runs[0]?.run_name, 'baseline');
});

test('prepares through HTTP and never owns server lifecycle', async () => {
  const fakeFetch = async (): Promise<Response> => new Response(JSON.stringify({run: {run_id: '019'}}), {status: 201});
  const id = await new StataMcpClient('http://127.0.0.1:8765', 'token', fakeFetch).prepare({
    run_name: 'human-run', dofile_content: 'display 1', intent: 'Check display',
  });
  assert.equal(id, '019');
});
