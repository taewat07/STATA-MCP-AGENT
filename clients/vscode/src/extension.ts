import * as vscode from 'vscode';
import {RunView, StataMcpClient} from './client';

class RunItem extends vscode.TreeItem {
  constructor(readonly run: RunView) {
    super(run.run_name, vscode.TreeItemCollapsibleState.None);
    this.description = run.status;
    this.tooltip = `${run.run_id}\n${run.actor_type}/${run.actor_client}\n${run.created_at}`;
  }
}

class RunProvider implements vscode.TreeDataProvider<RunItem> {
  private readonly changed = new vscode.EventEmitter<void>();
  readonly onDidChangeTreeData = this.changed.event;
  private runs: RunView[] = [];
  constructor(private readonly client: () => StataMcpClient) {}
  getTreeItem(item: RunItem): vscode.TreeItem { return item; }
  getChildren(): RunItem[] { return this.runs.slice().reverse().map(run => new RunItem(run)); }
  async refresh(): Promise<void> { this.runs = await this.client().runs(); this.changed.fire(); }
}

function configuredClient(): StataMcpClient {
  const config = vscode.workspace.getConfiguration('stataMcp');
  return new StataMcpClient(config.get<string>('dashboardUrl', ''), config.get<string>('token', ''));
}

export function activate(context: vscode.ExtensionContext): void {
  const provider = new RunProvider(configuredClient);
  context.subscriptions.push(vscode.window.registerTreeDataProvider('stataMcp.runs', provider));
  context.subscriptions.push(vscode.commands.registerCommand('stataMcp.refreshRuns', () => provider.refresh()));
  context.subscriptions.push(vscode.commands.registerCommand('stataMcp.prepareActiveDofile', async () => {
    const editor = vscode.window.activeTextEditor;
    if (!editor || editor.document.languageId !== 'stata') throw new Error('Open a Stata do-file first');
    const name = await vscode.window.showInputBox({prompt: 'Descriptive run name'});
    const intent = await vscode.window.showInputBox({prompt: 'Analysis intent'});
    if (!name || !intent) return;
    const runId = await configuredClient().prepare({run_name: name, intent, dofile_content: editor.document.getText()});
    vscode.window.showInformationMessage(`Prepared STATA-MCP run ${runId}`);
    await provider.refresh();
  }));
}

export function deactivate(): void {}
