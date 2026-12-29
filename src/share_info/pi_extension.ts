// share-info 가 만든 pi 확장. 고치지 마세요. `share-info pi` 를 다시 실행하면 덮어씁니다.
//
// pi 의 일을 보고 `share-info hook` 에 넘기기만 한다. 무엇을 어느 프로젝트에 남길지는 모두 그쪽(파이썬)이 정하므로
// Claude Code, Copilot 과 같은 저장 파일, 같은 규칙을 쓴다. 켜지 않은 저장소에서는 처음 한 번만 묻고 조용히 있는다.
//
// pi 는 이 PC 에서 돌고 도구만 SSH 로 서버의 파일을 고칠 때는, 같은 SSH 로 **서버의** share-info 에 넘긴다.
// 기록, 프로젝트 구분, 확인, 커밋 번호가 모두 서버의 것이라 VS Code 원격 창의 Copilot 과 한 기록을 쓴다.
import { type ChildProcess, spawn, spawnSync } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import { closeSync, mkdirSync, openSync, readdirSync, readFileSync, readSync, renameSync, statSync, unlinkSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join, posix, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const RUN: string[] = ["share-info"]; // init 이 이 컴퓨터의 파이썬으로 바꿔 적는다
const NAME = "share-info";
const HEAD = "[share-info 가 넣은 글입니다. 사용자가 친 글이 아닙니다]\n"; // pi 는 확장이 넣은 글을 모델에 사용자 글로 보낸다
const WAIT = 30_000;
const KEEP = 90 * 86_400_000; // 보내지 못한 기록도 다른 기록처럼 90일까지만 둔다
const REST = 20_000; // 끊긴 서버를 다시 두드리기까지
const HOME = process.env.SHARE_INFO_HOME || join(homedir(), ".share-info");
const PARENT = "SHARE_INFO_PI"; // 이 pi 가 띄운 다른 pi 가 물려받는 표시: 세션 번호|서버
const HERE = Symbol.for("share-info.pi"); // 확장이 두 곳에 깔려도 한 세션은 하나만 기록한다
const QUIET = new Set(["grep", "find", "ls", "codemode", "tool_search"]); // 남길 것이 없는 도구
const ODD = /[\u00a0\u2000-\u200a\u202f\u205f\u3000\u2018\u2019]/; // pi 가 비슷한 이름의 파일을 대신 찾을 수 있는 글자

type Out = {
	additionalContext?: string;
	systemMessage?: string;
	decision?: string;
	reason?: string;
	error?: string;
	shareInfo?: { mcp?: { command: string; args: string[] } | null; off?: boolean };
};
type Row = Record<string, unknown> & { at: number };
type Remote = { host: string; cwd: string };
type Mark = { mtime: bigint; ctime: bigint; size: bigint; ino: bigint } | null;

/** 도구가 도는 서버. pi 공식 예제(ssh.ts)의 `--ssh 사용자@서버:/경로`, 없으면 사람이 `share-info pi --ssh` 로 이 폴더에 적어 둔 것. */
function target(cwd: string): string {
	const a = process.argv;
	const i = a.indexOf("--ssh");
	const flag = (i > 0 ? a[i + 1] : a.find((x) => x.startsWith("--ssh="))?.slice(6)) || process.env.SHARE_INFO_SSH;
	if (flag) return flag;
	try {
		const map: Record<string, string> = JSON.parse(readFileSync(join(HOME, "pi.json"), "utf8")).remotes ?? {};
		for (const [dir, to] of Object.entries(map).sort((x, y) => y[0].length - x[0].length)) {
			const rest = under(cwd, dir);
			if (rest !== undefined) return to.replace(/\/+$/, "") + rest;
		}
	} catch {}
	return "";
}

/** dir 안이면 그 뒤의 경로(/로 시작하거나 빈 글), 아니면 undefined. 윈도우의 \\ 는 / 로. */
function under(p: string, dir: string): string | undefined {
	const [x, d] = [p, dir].map((s) => s.replace(/\\/g, "/").replace(/\/+$/, ""));
	return x === d ? "" : x.startsWith(`${d}/`) ? x.slice(d.length) : undefined;
}

const SSH = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3"];
const quote = (s: string) => `'${s.replace(/'/g, `'\\''`)}'`;

/** 서버의 share-info. 접속만 하고 명령을 돌리면 PATH 가 짧아, init 이 만들어 둔 실행 파일을 먼저 찾는다. */
function overSsh(r: Remote, args: string[], env = ""): string[] {
	const inner = `cd ${quote(r.cwd)} || exit 3; S="\${SHARE_INFO_HOME:-$HOME/.share-info}/bin/share-info"; [ -x "$S" ] || S=share-info; ${env}exec "$S" ${args.map(quote).join(" ")}`;
	return [...SSH, r.host, `sh -c ${quote(inner)}`];
}

/** share-info 하나를 띄워 두고 한 줄에 하나씩 묻고 답을 받는다. 일마다 새로 띄우거나 새로 접속하지 않는다. */
class Line {
	private p?: ChildProcess;
	private wait?: { done: (o: Out) => void; fail: (e: Error) => void };
	private cmd: () => string[];
	ready = false; // 한 번이라도 답을 받았다
	constructor(cmd: () => string[]) {
		this.cmd = cmd;
	}
	private open(): ChildProcess {
		const [exe, ...args] = this.cmd();
		const p = spawn(exe, args, { cwd: homedir(), stdio: ["pipe", "pipe", "pipe"], windowsHide: true });
		let buf = Buffer.alloc(0);
		let err = "";
		const over = (e: Error & { code?: unknown }) => {
			if (this.p !== p) return;
			this.p = undefined;
			this.wait?.fail(e);
			this.wait = undefined;
		};
		p.stdout?.on("data", (d: Buffer) => {
			buf = Buffer.concat([buf, d]);
			for (let i = buf.indexOf(10); i >= 0; i = buf.indexOf(10)) {
				const row = buf.toString("utf8", 0, i);
				buf = buf.subarray(i + 1);
				if (!row.startsWith("{")) continue; // 서버의 로그인 인사말
				const w = this.wait;
				this.wait = undefined;
				this.ready = true;
				try {
					w?.done(JSON.parse(row));
				} catch (e: any) {
					w?.fail(e);
				}
			}
		});
		p.stderr?.on("data", (d) => (err = (err + d).slice(-300)));
		p.stdin?.on("error", () => {});
		p.on("error", (e) => over(e));
		p.on("close", (code) => over(Object.assign(new Error(err.trim() || `종료 코드 ${code}`), { code })));
		p.unref();
		return p;
	}
	ask(row: object): Promise<Out> {
		return new Promise((done, fail) => {
			const p = (this.p ??= this.open());
			const timer = setTimeout(() => {
				this.wait = undefined;
				this.close();
				fail(new Error("30초 안에 답이 없음"));
			}, WAIT);
			this.wait = { done: (o) => (clearTimeout(timer), done(o)), fail: (e) => (clearTimeout(timer), fail(e)) };
			p.stdin?.write(`${JSON.stringify(row)}\n`);
		});
	}
	close() {
		const p = this.p;
		this.p = undefined;
		p?.stdin?.end();
		if (p) setTimeout(() => p.kill(), 2000).unref();
	}
}

/** 파일에 두기 전에 비밀값을 가린다. 규칙은 파이썬 쪽 하나뿐이다. 못 가리면 undefined. */
function masked(row: Row): Row | undefined {
	try {
		const r = spawnSync(RUN[0], [...RUN.slice(1), "hook", "mask"], { input: `${JSON.stringify(row)}\n`, encoding: "utf8", timeout: 10_000, windowsHide: true });
		return JSON.parse(r.stdout);
	} catch {
		return undefined;
	}
}

/** 끊긴 동안의 기록을 이 PC 에 둔다. pi 를 닫아도 남고, 같은 서버로 다시 열면 이어서 보낸다 (어느 프로젝트의 것인지는 줄마다 적혀 있다). */
class Shelf {
	rows: Row[] = [];
	private bare = new Set<Row>(); // 비밀값을 가리지 못해 파일에 적지 않는 것. 이 pi 가 떠 있는 동안만 갖고 있는다
	private file: string;
	private dir = join(HOME, "pi-waiting");
	private key: string;
	constructor(host: string, sid: string) {
		this.key = createHash("sha256").update(host).digest("hex").slice(0, 16);
		this.file = join(this.dir, `${this.key}-${process.pid}-${sid.replace(/[^\w-]/g, "")}.jsonl`);
	}
	/** 먼저 닫힌 pi 가 두고 간 것. 두 번 보내도 서버가 번호를 보고 한 번만 적는다. */
	adopt() {
		const names: string[] = [];
		try {
			for (const n of readdirSync(this.dir).sort()) {
				const path = join(this.dir, n);
				if (statSync(path).mtimeMs < Date.now() - KEEP) unlinkSync(path);
				else if (n.startsWith(`${this.key}-`) && n.endsWith(".jsonl")) names.push(n);
			}
		} catch {}
		for (const n of names) {
			const path = join(this.dir, n);
			const pid = Number(n.split("-")[1]);
			if (path !== this.file && alive(pid)) continue;
			try {
				const got = readFileSync(path, "utf8").split("\n").filter(Boolean).flatMap((x) => {
					try {
						return [JSON.parse(x) as Row];
					} catch {
						return []; // 적다가 꺼진 마지막 줄
					}
				});
				this.rows = [...this.rows, ...got];
				this.save();
				if (path !== this.file) unlinkSync(path);
			} catch {}
		}
	}
	add(row: Row) {
		const safe = masked(row);
		if (!safe) this.bare.add(row);
		this.rows.push(safe ?? row);
		this.save();
	}
	save() {
		try {
			const rows = this.rows.filter((r) => !this.bare.has(r));
			if (!rows.length) return void unlinkSync(this.file);
			mkdirSync(this.dir, { recursive: true, mode: 0o700 });
			const tmp = `${this.file}.tmp`;
			writeFileSync(tmp, rows.map((r) => `${JSON.stringify(r)}\n`).join(""), { mode: 0o600 });
			renameSync(tmp, this.file);
		} catch {}
	}
}

function alive(pid: number): boolean {
	if (pid === process.pid) return true;
	try {
		process.kill(pid, 0);
		return true;
	} catch (e: any) {
		return e?.code === "EPERM";
	}
}

/** 경로를 적지 않았으면 접속한 자리. */
function where(host: string): Promise<string> {
	return new Promise((done, fail) => {
		const p = spawn(SSH[0], [...SSH.slice(1), host, "pwd"], { stdio: ["ignore", "pipe", "pipe"], windowsHide: true });
		let out = "";
		let err = "";
		p.stdout.on("data", (d) => (out += d));
		p.stderr.on("data", (d) => (err = (err + d).slice(-300)));
		p.on("error", fail);
		p.on("close", (code) => (code === 0 && out.trim() ? done(out.trim().split("\n").pop() ?? "") : fail(new Error(err.trim() || `종료 코드 ${code}`))));
	});
}

function mark(path: string): Mark {
	try {
		const s = statSync(path, { bigint: true });
		return { mtime: s.mtimeNs, ctime: s.ctimeNs, size: s.size, ino: s.ino };
	} catch {
		return null;
	}
}

/** 고쳤다는 파일이 정말 이 컴퓨터에서 바뀌었나. 알 수 없으면 undefined. 시계를 견주지 않는다 (네트워크 폴더는 시계가 다르다). */
function changedHere(path: string, before: Mark, tool: string, input: any): boolean | undefined {
	const after = mark(path);
	if (!after) return tool === "write" || !ODD.test(path) ? false : undefined;
	if (!before || (["mtime", "ctime", "size", "ino"] as const).some((k) => before[k] !== after[k])) return true;
	try {
		const now = readFileSync(path, "utf8"); // 시각을 거칠게 적는 파일 시스템
		const want = tool === "write" ? input?.content : input?.edits?.[0]?.newText;
		return typeof want === "string" && want !== "" ? now.replace(/\r\n/g, "\n").includes(want.replace(/\r\n/g, "\n")) : undefined;
	} catch {
		return undefined;
	}
}

function digest(path: string): string | undefined {
	try {
		return createHash("sha256").update(readFileSync(path)).digest("hex");
	} catch {
		return undefined;
	}
}

/** `ssh 서버 '명령'` 으로 돌렸으면 그 안의 명령. 서버의 기록에 서버에서 친 것처럼 남아야 시험 결과를 알아본다. */
function unwrap(command: string, host: string): string {
	const m = /^\s*ssh\s+(?:-\S+\s+)*(\S+)\s+(['"])([\s\S]*)\2\s*$/.exec(command);
	return m && m[1] === host && !m[3].includes(m[2]) ? m[3] : command;
}

/** 갈라져 나온 세션이면 원래 세션의 번호. */
function parentId(file?: string): string | undefined {
	if (!file) return undefined;
	try {
		const f = openSync(file, "r");
		const b = Buffer.alloc(8192);
		const n = readSync(f, b, 0, b.length, 0);
		closeSync(f);
		return JSON.parse(b.toString("utf8", 0, n).split("\n")[0]).id;
	} catch {
		return undefined;
	}
}

export default function (pi: ExtensionAPI) {
	const owners: Map<string, object> = ((globalThis as any)[HERE] ??= new Map());
	const me = {};
	let sid = "";
	let as = ""; // 기록할 세션. 다른 pi 가 띄운 것이면 그 세션
	let on = false;
	let nested = false;
	let byAgent = false; // 사람이 아니라 다른 에이전트가 띄웠다
	let remote: Remote | null = null;
	let local = "";
	let told = "";
	let line: Line | null = null;
	let shelf: Shelf | null = null;
	let retry = 0;
	let owed = false; // 끊겨서 세션 시작 때 이력을 주지 못했다
	let again = false;
	let stopped = false;
	let last: { text: string; reason: string; error: string } | null = null;
	let tail: Promise<unknown> = Promise.resolve();
	let waiting: string[] = [];
	const before = new Map<string, Mark>();

	const place = (r: Remote | null) => (r ? `${r.host}:${r.cwd}` : "");

	function tell(ctx: ExtensionContext, why: string, kind: "info" | "warning" = "warning") {
		if (told === why) return;
		told = why;
		ctx.hasUI ? ctx.ui.notify(why, kind) : console.error(why);
	}

	/** 순서대로 하나씩. 실패해도 pi 의 일을 막지 않되, 기록이 안 된다는 것은 알린다. */
	function hook(ctx: ExtensionContext, event: string, body: object = {}): Promise<Out> {
		const row: Row = { agent: "pi", event_id: randomUUID(), hook_event_name: event, session_id: as, ...(nested ? { agent_id: sid } : {}), cwd: remote?.cwd ?? ctx.cwd, ...body, at: Date.now() };
		const job = tail.then(() => deliver(ctx, row));
		tail = job.catch(() => {});
		return job;
	}

	/** 시각은 '얼마 전' 으로 보낸다. PC 와 서버의 시계가 달라도 서버의 기록끼리 앞뒤가 맞게. */
	const post = (row: Row, late: boolean) => (line as Line).ask({ ...row, at: undefined, age: Math.max(0, Date.now() - row.at), late });

	async function deliver(ctx: ExtensionContext, row: Row): Promise<Out> {
		if (!line) return {};
		if (shelf?.rows.length && !(await flush(ctx))) return shelf.add(row), {};
		try {
			return heard(ctx, await post(row, false));
		} catch (e: any) {
			const why = String(e?.message ?? e).slice(0, 200);
			// ssh 는 접속이 안 되면 255 로 끝난다. 답을 받아 본 적 없이 다른 번호로 끝나면 서버의 설치나 경로 문제라, 쌓아 두지 않는다
			if (!shelf || (!line.ready && typeof e?.code === "number" && e.code !== 255)) {
				on = false;
				const fix = e?.code === 3 ? "서버에 그 폴더가 없습니다" : e?.code === 127 ? "서버에 share-info 가 없습니다. 서버의 그 저장소에서 설치하고 `share-info init --pi --vscode` 를 실행하세요" : why;
				tell(ctx, `share-info 가 이 세션을 기록하지 못합니다${remote ? ` (${place(remote)})` : ""}: ${fix}`);
				return {};
			}
			shelf.add(row);
			retry = Date.now() + REST;
			tell(ctx, `share-info: ${remote?.host} 와 연결이 끊겨 기록을 이 PC 에 두었습니다. 다시 연결되면 순서대로 보냅니다 (${why})`);
			return {};
		}
	}

	/** 받기는 했는데 적지 못했다 (디스크가 찼거나 저장 파일이 잠겼거나). 조용히 넘기지 않는다. */
	function heard(ctx: ExtensionContext, out: Out): Out {
		if (out.error) tell(ctx, `share-info 가 ${remote ? `${remote.host} 에서 ` : ""}기록하지 못한 일이 있습니다: ${out.error}`);
		return out;
	}

	/** 밀린 것을 보낸다. 다 보냈으면 true. */
	async function flush(ctx: ExtensionContext): Promise<boolean> {
		if (!shelf || Date.now() < retry) return false;
		const n = shelf.rows.length;
		while (shelf.rows.length) {
			try {
				const out = heard(ctx, await post(shelf.rows[0], true));
				if (shelf.rows[0].session_id === as && shelf.rows[0].hook_event_name === "SessionStart") {
					began(ctx, out);
					owed = on;
				}
			} catch (e: any) {
				if (!line?.ready && typeof e?.code === "number" && e.code !== 255) on = false;
				retry = Date.now() + REST;
				return false;
			}
			shelf.rows.shift();
			shelf.save();
		}
		tell(ctx, `share-info: 밀린 기록 ${n}개를 ${remote?.host} 로 보냈습니다`, "info");
		if (owed) {
			const row: Row = { agent: "pi", event_id: randomUUID(), hook_event_name: "SessionStart", session_id: as, cwd: remote?.cwd ?? ctx.cwd, source: "again", at: Date.now() };
			const out = await post(row, false).catch((): Out => ({}));
			owed = false;
			if (out.additionalContext) ctx.isIdle() ? waiting.push(out.additionalContext) : say(out.additionalContext);
		}
		return true;
	}

	/** 서버나 이 컴퓨터의 share-info 가 이 세션을 받았다. */
	function began(ctx: ExtensionContext, out: Out) {
		on = Boolean(out.shareInfo && !out.shareInfo.off);
		if (!on) return;
		process.env[PARENT] = `${sid}|${place(remote)}`;
		const m = out.shareInfo?.mcp;
		if (m && typeof pi.registerMcpServer === "function") {
			const session = `pi:${sid}`;
			const cmd = remote ? overSsh(remote, ["mcp", "--project", remote.cwd], `SHARE_INFO_SESSION=${quote(session)} `) : [m.command, ...m.args];
			pi.registerMcpServer(NAME, {
				command: cmd[0],
				args: cmd.slice(1),
				...(remote ? {} : { env: { SHARE_INFO_SESSION: session } }),
				exposure: "direct",
				description: "이 저장소의 작업 이력과 지정한 지식",
			});
		}
		if (ctx.hasUI) ctx.ui.setStatus(NAME, `share-info 기록 중${remote ? ` (${remote.host})` : ""}`);
	}

	/** 도구가 받은 경로를 그 도구가 실제로 쓰는 모양으로. 서버에서 돌면 서버의 경로로 바꾼다. */
	function pathOf(raw: string, cwd: string): string {
		let p = raw.startsWith("@") ? raw.slice(1) : raw;
		try {
			if (p.startsWith("file://")) p = fileURLToPath(p);
		} catch {}
		if (p === "~" || p.startsWith("~/")) p = homedir() + p.slice(1);
		return resolve(cwd, p);
	}

	/** 기록에 적을 경로. 서버에서 도는 도구면 서버의 경로로 바꾼다 (모델이 서버 경로를 그대로 적기도 한다). */
	function sent(raw: string, p: string): string {
		if (!remote) return p;
		const rest = under(p, local);
		return rest !== undefined ? posix.join(remote.cwd, rest) : raw;
	}

	function leave() {
		if (owners.get(sid) === me) owners.delete(sid);
		if (process.env[PARENT]?.split("|")[0] === sid) delete process.env[PARENT];
	}

	pi.on("session_start", async (event, ctx) => {
		sid = ctx.sessionManager.getSessionId();
		on = false;
		if (owners.has(sid) && owners.get(sid) !== me) return;
		owners.set(sid, me);
		local = resolve(ctx.cwd);
		owed = false;
		remote = null;
		shelf = null;
		const want = target(local);
		if (want) {
			const m = /^((?:[^:\s/]|\[[^\]]*\])+)(?::(.+))?$/.exec(want);
			try {
				if (!m || m[1].startsWith("-")) throw new Error(`서버 주소를 읽지 못함: ${want}`);
				remote = { host: m[1], cwd: m[2] ?? (await where(m[1])) };
			} catch (e: any) {
				return tell(ctx, `share-info: 서버의 어느 폴더인지 알 수 없어 이 세션을 기록하지 않습니다 (${String(e?.message ?? e).slice(0, 200)})`);
			}
			shelf = new Shelf(remote.host, sid);
			shelf.adopt();
		}
		const r = remote;
		line = new Line(() => (r ? overSsh(r, ["hook", "serve"]) : [...RUN, "hook", "serve"]));
		const [boss, at] = (process.env[PARENT] ?? "").split("|");
		const inside = Boolean(boss) && boss !== sid && ctx.mode !== "tui";
		nested = inside && at === place(remote);
		as = nested ? boss : sid;
		byAgent = ctx.mode !== "tui" && Boolean(inside || process.env.PI_SESSION_ID || process.env.CLAUDECODE || process.env.COPILOT_CLI);
		on = true;
		if (nested) return;
		const have = event.reason === "reload" && ctx.sessionManager.getEntries().some((e: any) => e.type === "custom_message" && e.customType === NAME);
		const out = await hook(ctx, "SessionStart", {
			source: have ? "reload" : event.reason === "reload" ? "again" : event.reason,
			model: ctx.model ? `${ctx.model.provider}/${ctx.model.id}` : undefined,
			parent_session: parentId(ctx.sessionManager.getHeader()?.parentSession),
		});
		if (!on || shelf?.rows.length) return; // 기록할 수 없거나, 끊겨서 PC 에 둔 것. 다시 연결되면 flush 가 이어서 한다
		began(ctx, out);
		// 켜지 않은 저장소나 '기록 중지' 한 세션이면 조용히 있는다. 서버를 적어 준 사람에게는 알린다
		if (!on && out.shareInfo?.off) tell(ctx, "share-info: 기록을 멈춘 세션입니다. 기록하려면 새 세션을 여세요", "info");
		else if (!on && remote && !out.error) tell(ctx, `share-info: ${place(remote)} 는 pi 기록을 켜지 않은 저장소입니다. 서버의 그 저장소에서 \`share-info init --pi --vscode\` 를 실행하면 기록합니다`);
		if (out.additionalContext) waiting.push(out.additionalContext);
	});

	pi.on("input", async (event, ctx) => {
		again = false;
		if (!on || nested) return;
		// 사람이 친 글이라고 할 수 있을 때만 사람의 말로 둔다. 다른 확장이나 프로그램이 넣은 것은 아니다
		const typed = event.source === "interactive" && (ctx.mode === "tui" || (ctx.mode === "print" && !byAgent));
		const out = await hook(ctx, "UserPromptSubmit", { prompt: event.text, untyped: !typed });
		if (out.systemMessage && ctx.hasUI) ctx.ui.notify(out.systemMessage, "info");
		if (!out.additionalContext) return;
		if (event.streamingBehavior) say(out.additionalContext);
		else waiting.push(out.additionalContext);
	});

	const say = (content: string) => pi.sendMessage({ customType: NAME, content: HEAD + content, display: false }, { deliverAs: "steer" });

	pi.on("before_agent_start", async () => {
		stopped = false;
		last = null;
		if (!waiting.length) return;
		const content = HEAD + waiting.join("\n\n");
		waiting = [];
		return { message: { customType: NAME, content, display: false } };
	});

	pi.on("tool_call", async (event, ctx) => {
		try {
			const p = (event.input as any)?.path;
			if (on && (event.toolName === "write" || event.toolName === "edit") && typeof p === "string") before.set(event.toolCallId, mark(pathOf(p, ctx.cwd)));
		} catch {} // 여기서 실패하면 pi 가 도구를 막는다
	});

	pi.on("tool_result", async (event, ctx) => {
		if (!on || QUIET.has(event.toolName)) return;
		const input = event.input as any;
		const name = event.toolName;
		const known = name === "write" || name === "edit" || name === "read";
		let args: any = input;
		let sha: string | undefined;
		if (known) {
			if (typeof input?.path !== "string") return;
			const p = pathOf(input.path, ctx.cwd);
			args = { path: sent(input.path, p) };
			if (name !== "read" && !event.isError) {
				const here = changedHere(p, before.get(event.toolCallId) ?? null, name, input);
				before.delete(event.toolCallId);
				if (!remote && here === false) return off(ctx, event, await hook(ctx, "Elsewhere", { files: [args.path] }));
				if (remote && here) sha = digest(p); // 폴더를 서버에서 붙여 쓰는 것이면 서버의 파일과 같다. 다르면 이 PC 의 파일만 바뀐 것
			}
		} else if (typeof input?.command === "string") args = { command: remote ? unwrap(input.command, remote.host) : input.command };
		const text = event.content.map((c: any) => (c.type === "text" ? c.text : "")).join("\n");
		const code = (event as any).structuredContent?.exit_code;
		const out = await hook(ctx, "PostToolUse", {
			tool_name: name,
			tool_input: args,
			tool_use_id: event.toolCallId,
			local_sha: sha,
			is_error: event.isError,
			...(typeof code === "number" ? { exit_code: code } : {}),
			tool_result: known ? "" : text.length > 9000 ? `${text.slice(0, 4000)}\n…\n${text.slice(-4000)}` : text,
		});
		if (out.shareInfo?.off) return off(ctx, event, out);
		if (!out.additionalContext) return;
		if (event.parentToolCallId) return void say(out.additionalContext); // 스크립트 안에서 부른 것이라 결과가 모델에 안 보인다
		return more(event, out.additionalContext);
	});

	const more = (event: any, text?: string) =>
		text ? { content: [...event.content, { type: "text" as const, text: `[${NAME}] ${text}` }], ...(event.structuredContent === undefined ? {} : { structuredContent: event.structuredContent }) } : undefined;

	/** 도구가 기록하던 곳과 다른 곳의 파일을 고친다. 섞이지 않게 멈추고, 확인 도구도 거둔다. */
	function off(ctx: ExtensionContext, event: any, out: Out) {
		on = false;
		try {
			pi.unregisterMcpServer(NAME);
		} catch {}
		leave();
		if (ctx.hasUI) ctx.ui.setStatus(NAME, undefined);
		if (out.systemMessage) tell(ctx, out.systemMessage);
		return more(event, out.additionalContext);
	}

	pi.on("message_end", async (event) => {
		const m = event.message as any;
		if (m.role !== "assistant") return;
		const text = (m.content ?? []).map((c: any) => (c.type === "text" ? c.text : "")).join("\n").trim();
		last = { text, reason: m.stopReason ?? "", error: m.errorMessage ?? "" };
	});

	async function stop(ctx: ExtensionContext): Promise<Out> {
		if (!on || nested || stopped || !last || last.reason === "aborted") return {};
		stopped = true;
		if (last.reason === "error") return hook(ctx, "StopFailure", { error: last.error.slice(0, 500) });
		return hook(ctx, "Stop", { last_assistant_message: last.text, stop_hook_active: again });
	}

	pi.on("agent_before_settle", async (event, ctx) => {
		const out = await stop(ctx);
		if (out.decision !== "block" || again || !out.reason) return;
		again = true;
		stopped = false;
		return { entries: [...event.entries, { type: "custom_message" as const, customType: NAME, content: HEAD + out.reason, display: false }], continue: true };
	});

	pi.on("agent_settled", async (_event, ctx) => {
		await stop(ctx); // 오류로 끝나 앞의 차례가 오지 않은 것
	});

	pi.on("session_compact", async (_event, ctx) => {
		if (!on || nested) return;
		const out = await hook(ctx, "SessionStart", { source: "compact" });
		if (out.additionalContext) say(out.additionalContext);
	});

	pi.on("session_shutdown", async (event, ctx) => {
		if (on && !nested && event.reason !== "reload") await hook(ctx, "SessionEnd", { reason: event.reason });
		on = false;
		line?.close();
		leave();
	});
}
