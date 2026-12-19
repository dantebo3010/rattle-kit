"use strict";
// Scaffold extension: wires contract markdown to `rattle-kit lsp`
// over stdio using a minimal built-in LSP client (no npm deps, so
// install-from-source is copy-and-reload). Diagnostics come from
// rattle-kit lint heuristics; they prove nothing.
const vscode = require("vscode");
const { spawn } = require("child_process");

let proc = null;
let buffer = Buffer.alloc(0);
let nextId = 1;
const pending = new Map();
const diagnostics = vscode.languages.createDiagnosticCollection("rattle-kit");

function send(msg) {
  const body = JSON.stringify(msg);
  proc.stdin.write(`Content-Length: ${Buffer.byteLength(body)}\r\n\r\n${body}`);
}

function request(method, params) {
  const id = nextId++;
  return new Promise((resolve) => {
    pending.set(id, resolve);
    send({ jsonrpc: "2.0", id, method, params });
  });
}

function notify(method, params) {
  send({ jsonrpc: "2.0", method, params });
}

function onData(chunk) {
  buffer = Buffer.concat([buffer, chunk]);
  for (;;) {
    const headerEnd = buffer.indexOf("\r\n\r\n");
    if (headerEnd === -1) return;
    const header = buffer.slice(0, headerEnd).toString("ascii");
    const match = /Content-Length: (\d+)/i.exec(header);
    if (!match) { buffer = buffer.slice(headerEnd + 4); continue; }
    const len = parseInt(match[1], 10);
    if (buffer.length < headerEnd + 4 + len) return;
    const body = buffer.slice(headerEnd + 4, headerEnd + 4 + len).toString("utf8");
    buffer = buffer.slice(headerEnd + 4 + len);
    let msg;
    try { msg = JSON.parse(body); } catch { continue; }
    if (msg.id !== undefined && pending.has(msg.id)) {
      pending.get(msg.id)(msg.result);
      pending.delete(msg.id);
    } else if (msg.method === "textDocument/publishDiagnostics") {
      const uri = vscode.Uri.parse(msg.params.uri);
      const items = (msg.params.diagnostics || []).map((d) => {
        const range = new vscode.Range(
          d.range.start.line, d.range.start.character,
          d.range.end.line, d.range.end.character);
        const severity = d.severity === 1
          ? vscode.DiagnosticSeverity.Error
          : d.severity === 2
            ? vscode.DiagnosticSeverity.Warning
            : vscode.DiagnosticSeverity.Information;
        const diag = new vscode.Diagnostic(range, d.message, severity);
        diag.source = d.source || "rattle-kit";
        diag.code = d.code;
        return diag;
      });
      diagnostics.set(uri, items);
    }
  }
}

function isContract(doc) {
  return doc.languageId === "rattle-contract" ||
    (doc.languageId === "markdown" && /[\\/]contracts[\\/]/.test(doc.uri.fsPath));
}

function openDoc(doc) {
  if (!proc || !isContract(doc)) return;
  notify("textDocument/didOpen", {
    textDocument: {
      uri: doc.uri.toString(), languageId: "rattle-contract",
      version: doc.version, text: doc.getText(),
    },
  });
}

async function start(context) {
  const cfg = vscode.workspace.getConfiguration("rattleKit");
  if (!cfg.get("enableLsp")) return;
  const command = cfg.get("command") || "rattle-kit";
  proc = spawn(command, ["lsp"], { stdio: ["pipe", "pipe", "pipe"] });
  proc.stdout.on("data", onData);
  proc.on("error", (err) => {
    vscode.window.showWarningMessage(
      `rattle-kit lsp failed to start (${err.message}). ` +
      "Install rattle-kit or set rattleKit.command. fix: pip install git+https://github.com/gsing120/rattle-kit");
    proc = null;
  });
  await request("initialize", {
    processId: process.pid,
    rootUri: vscode.workspace.workspaceFolders?.[0]?.uri.toString() ?? null,
    capabilities: {},
  });
  notify("initialized", {});
  vscode.workspace.textDocuments.forEach(openDoc);
}

function stop() {
  if (!proc) return;
  try { notify("shutdown", null); notify("exit", null); } catch {}
  proc.kill();
  proc = null;
  diagnostics.clear();
}

function activate(context) {
  context.subscriptions.push(diagnostics);
  context.subscriptions.push(
    vscode.commands.registerCommand("rattleKit.restartLsp", async () => {
      stop();
      await start(context);
    }));
  context.subscriptions.push(
    vscode.workspace.onDidOpenTextDocument(openDoc));
  context.subscriptions.push(
    vscode.workspace.onDidChangeTextDocument((e) => {
      if (!proc || !isContract(e.document)) return;
      notify("textDocument/didChange", {
        textDocument: { uri: e.document.uri.toString(), version: e.document.version },
        contentChanges: [{ text: e.document.getText() }],
      });
    }));
  context.subscriptions.push(
    vscode.workspace.onDidCloseTextDocument((doc) => {
      if (!proc || !isContract(doc)) return;
      notify("textDocument/didClose", { textDocument: { uri: doc.uri.toString() } });
      diagnostics.delete(doc.uri);
    }));
  start(context);
}

function deactivate() { stop(); }

module.exports = { activate, deactivate };
