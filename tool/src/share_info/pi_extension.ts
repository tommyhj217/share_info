// share-info 가 만든 pi 확장. 고치지 마세요. `share-info pi` 를 다시 실행하면 덮어씁니다.
//
// pi 의 일을 보고 `share-info hook` 에 넘기기만 한다. 무엇을 어느 프로젝트에 남길지는 모두 그쪽(파이썬)이 정하므로
// Claude Code, Copilot 과 같은 저장 파일, 같은 규칙을 쓴다. 켜지 않은 저장소에서는 처음 한 번만 묻고 조용히 있는다.
//
// pi 는 이 PC 에서 돌고 도구만 SSH 로 서버의 파일을 고칠 때는, 같은 SSH 로 **서버의** share-info 에 넘긴다.
// 기록, 프로젝트 구분, 확인, 커밋 번호가 모두 서버의 것이라 VS Code 원격 창의 Copilot 과 한 기록을 쓴다.
// pi-ssh-remote 를 쓰면 그 확장이 지금 어디에 붙어 있는지를 따라가고, 어디인지 분명하지 않으면 멈추고 알린다.
//
//   자리(Seat)  이 세션이 지금 기록하는 한 곳: 어느 컴퓨터의 어느 폴더. 자리를 뜨면 그 자리로 오는 답은 모두 버린다
//   줄(Wire)    한 컴퓨터의 share-info 와 잇는 길. 보내지 못한 기록은 여기에 남아, 자리를 떠도 제 프로젝트로 간다
import { type ChildProcess, spawn, spawnSync } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import { appendFileSync, closeSync, mkdirSync, openSync, readdirSync, readFileSync, readSync, renameSync, statSync, unlinkSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join, posix, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const RUN: string[] = ["share-info"]; // init 이 이 컴퓨터의 파이썬으로 바꿔 적는다
const NAME = "share-info";
const HEAD = "[share-info 가 넣은 글입니다. 사용자가 친 글이 아닙니다]\n"; // pi 는 확장이 넣은 글을 모델에 사용자 글로 보낸다
const WAIT = 30_000;
const KEEP = 90 * 86_400_000; // 보내지 못한 기록도 다른 기록처럼 90일까지만 둔다
const REST = 20_000; // 끊겼거나 적지 못한 서버를 다시 두드리기까지
const BYE = 5_000; // 닫거나 자리를 옮길 때 마지막 답을 기다리는 시간. 넘으면 PC 에 두고 다음에 보낸다
const HOME = process.env.SHARE_INFO_HOME || join(homedir(), ".share-info");
const PARENT = "SHARE_INFO_PI"; // 이 pi 가 띄운 다른 pi 가 물려받는 표시: 세션 번호|서버
const HERE = Symbol.for("share-info.pi"); // 확장이 두 곳에 깔려도 한 세션은 하나만 기록한다
const LIVE = Symbol.for("share-info.pi.waiting"); // 이 pi 에서 지금 쓰고 있는 대기 파일. 앞 세션이 두고 간 것과 가리려고
const OFF = /^\s*기록\s*(?:중지|하지\s*마)\s*[.!]?\s*$/; // hook.py 의 _OFF 와 같다. 끊겨 있어도 그 뒤의 글을 PC 에 남기지 않게 여기서도 안다
const OFF_ENTRY = "share-info-off"; // 세션에 적어 두는 표시. 다시 열거나 갈라져 나와도 꺼져 있게
const QUIET = new Set(["grep", "find", "ls", "codemode", "tool_search"]); // 남길 것이 없는 도구
const ODD = /[\u00a0\u2000-\u200a\u202f\u205f\u3000\u2018\u2019]/; // pi 가 비슷한 이름의 파일을 대신 찾을 수 있는 글자

type Out = {
	additionalContext?: string;
	systemMessage?: string;
	decision?: string;
	reason?: string;
	error?: string; // 받았지만 적지 못했다
	retry?: boolean; // 다시 보내면 될 수 있나
	kept?: boolean; // 보내지 못해 이 PC 에 두었다
	lost?: string; // 저쪽에 share-info 가 없어 보낼 수 없다
	shareInfo?: { id?: string; mcp?: { command: string; args: string[] } | null; off?: boolean; person?: boolean; gone?: boolean };
};
type Row = Record<string, unknown> & { at: number; cwd: string };
type Remote = { host: string; opts: string[]; cwd: string };
type Spot = { remote: Remote | null } | { odd: string };
type Seat = { wire: Wire; remote: Remote | null; cwd: string; as: string; nested: boolean; on: boolean; id: string; mcp: boolean; gone: boolean; owed: boolean; start: string; mine: Set<unknown> };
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

const hostOf = (r: Remote | null) => (r ? [...r.opts, r.host].join(" ") : ""); // 옵션이 없으면 전에 두던 이름과 같다
const place = (r: Remote | null) => (r ? `${r.host}:${r.cwd}` : "이 PC");
const keyOf = (s: Spot | undefined) => (!s ? "" : "odd" in s ? "?" : s.remote ? `${hostOf(s.remote)}:${s.remote.cwd}` : "pc");

/** 서버의 share-info. 접속만 하고 명령을 돌리면 PATH 가 짧아, init 이 만들어 둔 실행 파일을 먼저 찾는다. */
function overSsh(r: Remote, args: string[], env = ""): string[] {
	const inner = `${args[0] === "mcp" ? `cd ${quote(r.cwd)} || exit 3; ` : ""}S="\${SHARE_INFO_HOME:-$HOME/.share-info}/bin/share-info"; [ -x "$S" ] || S=share-info; ${env}exec "$S" ${args.map(quote).join(" ")}`;
	return [...SSH, ...r.opts, r.host, `sh -c ${quote(inner)}`];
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
	get open(): boolean {
		return this.p !== undefined;
	}
	private start(): ChildProcess {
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
			const p = (this.p ??= this.start());
			const timer = setTimeout(() => {
				this.wait = undefined;
				this.close();
				fail(new Error("30초 안에 답이 없음"));
			}, WAIT);
			this.wait = { done: (o) => (clearTimeout(timer), done(o)), fail: (e) => (clearTimeout(timer), fail(e)) };
			p.stdin?.write(`${line(row)}\n`);
		});
	}
	close() {
		const p = this.p;
		this.p = undefined;
		p?.stdin?.end();
		if (p) setTimeout(() => p.kill(), 2000).unref();
	}
}

/** 한 줄로. 길이로 자르다 반쪽이 된 글자는 저쪽에서 적지 못하므로 바꾼다. */
const line = (row: object) => JSON.stringify(row, (_k, v) => (typeof v === "string" ? v.toWellFormed() : v));

/** 파일에 두기 전에 비밀값을 가린다. 규칙은 파이썬 쪽 하나뿐이다. 못 가리면 undefined. */
function masked(row: Row): Row | undefined {
	try {
		const r = spawnSync(RUN[0], [...RUN.slice(1), "hook", "mask"], { input: `${line(row)}\n`, encoding: "utf8", timeout: 10_000, windowsHide: true });
		return JSON.parse(r.stdout);
	} catch {
		return undefined;
	}
}

type Job = { row: Row; late: boolean; done?: (o: Out) => void };
type Ears = { tell: (why: string, kind?: "info" | "warning") => void; late: (row: Row, out: Out) => void; empty: () => void; count: () => void };

/** 한 컴퓨터의 share-info 로 차례대로 보낸다. 적었다는 답을 받기 전에는 버리지 않는다.
 * 끊겼거나 저쪽이 적지 못하면 이 PC 의 파일에 두고 쉬었다가 다시 보낸다. 파일은 pi 를 닫아도 남고, 같은 컴퓨터로 다시 열면 이어서 보낸다
 * (어느 프로젝트의 것인지는 줄마다 적혀 있다). 두 번 가도 저쪽이 번호를 보고 한 번만 적는다. */
class Wire {
	private jobs: Job[] = [];
	private line: Line;
	private ears: Ears;
	private name: string;
	private key: string;
	private file: string;
	private dir = join(HOME, "pi-waiting");
	private bare = new Set<Row>(); // 비밀값을 가리지 못해 파일에 적지 않는 것. 이 pi 가 떠 있는 동안만 갖고 있는다
	private rest = 0; // 끊겨서 이때까지 쉰다
	private stuck = new Map<string, number>(); // 적지 못한 폴더와 다시 해 볼 때. 한 프로젝트가 고장 나도 다른 것은 보낸다
	private lost = "";
	private closed = false;
	private pumping?: Promise<void>;
	private timer?: ReturnType<typeof setTimeout>;
	readonly host: string;
	constructor(r: Remote | null, sid: string, ears: Ears) {
		this.host = hostOf(r);
		this.name = r ? r.host : "이 PC 의 share-info";
		this.ears = ears;
		this.line = new Line(() => (r ? overSsh(r, ["hook", "serve"]) : [...RUN, "hook", "serve"]));
		this.key = createHash("sha256").update(this.host || "이 PC").digest("hex").slice(0, 16);
		this.file = join(this.dir, `${this.key}-${process.pid}-${sid.replace(/[^\w-]/g, "")}.jsonl`);
		inUse().add(this.file);
		this.adopt();
	}
	get waiting(): number {
		return this.jobs.filter((j) => j.late).length;
	}
	/** 먼저 닫힌 세션이 두고 간 것. */
	private adopt() {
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
			if (path !== this.file && (pid === process.pid ? inUse().has(path) : alive(pid))) continue;
			try {
				for (const x of readFileSync(path, "utf8").split("\n").filter(Boolean)) {
					try {
						const row = JSON.parse(x) as Row;
						if (row.at > Date.now() - KEEP) this.jobs.push({ row, late: true });
					} catch {} // 적다가 꺼진 마지막 줄
				}
				if (this.save() && path !== this.file) unlinkSync(path);
			} catch {}
		}
		this.jobs.sort((a, b) => a.row.at - b.row.at); // 여러 세션이 두고 간 것도 일어난 순서로
		if (this.jobs.length) this.go();
	}
	send(row: Row): Promise<Out> {
		return new Promise((done) => {
			if (this.lost) return done({ lost: this.lost });
			this.jobs.push({ row, late: false, done });
			this.go();
		});
	}
	private go() {
		this.pumping ??= this.pump().finally(() => {
			this.pumping = undefined;
			if (!this.closed && (this.jobs.some((j) => !j.late) || this.next())) this.go(); // 마치는 사이에 들어온 것
		});
	}
	/** 지금 보낼 수 있는 맨 앞의 것. 같은 프로젝트의 앞선 것이 막혀 있으면 앞지르지 않는다. */
	private next(): Job | undefined {
		if (this.closed || this.lost || Date.now() < this.rest) return undefined;
		return this.jobs.find((j) => ![...this.stuck].some(([dir, until]) => Date.now() < until && (under(j.row.cwd, dir) !== undefined || under(dir, j.row.cwd) !== undefined)));
	}
	private async pump() {
		let sent = 0;
		for (let j = this.next(); j; j = this.next()) {
			const { row, late } = j;
			let out: Out;
			try {
				if (!this.line.open) await this.line.ask({}); // 접속하는 데 걸린 시간이 기록의 시각에 섞이지 않게
				// 시각은 '얼마 전' 으로 보낸다. PC 와 서버의 시계가 달라도 서버의 기록끼리 앞뒤가 맞게
				out = await this.line.ask({ ...row, at: undefined, age: Math.max(0, Date.now() - row.at), late });
			} catch (e: any) {
				if (this.closed) return;
				const why = String(e?.message ?? e).slice(0, 200);
				// ssh 는 접속이 안 되면 255 로 끝난다. 답을 받아 본 적 없이 다르게 끝나면 저쪽의 설치 문제라, 새 것을 쌓아 두지 않는다
				if (!this.line.ready && (e?.code === "ENOENT" || (typeof e?.code === "number" && e.code !== 255))) {
					this.lost = e.code === 127 ? "서버에 share-info 가 없습니다. 서버의 그 저장소에서 설치하고 `share-info init --pi --vscode` 를 실행하세요" : why;
					const now = this.jobs.filter((x) => !x.late);
					this.jobs = this.jobs.filter((x) => x.late);
					for (const x of now) x.done?.({ lost: this.lost });
					return;
				}
				this.rest = Date.now() + REST;
				const key = /Host key verification failed|Permission denied/.test(why) ? " PC 의 터미널에서 `ssh` 로 그 서버에 비밀번호 없이 접속되는지 한 번 확인해 주세요." : "";
				this.ears.tell(`share-info: ${this.name} 와 연결이 끊겨 기록을 이 PC 에 두었습니다. 다시 연결되면 순서대로 보냅니다.${key} (${why})`);
				break;
			}
			if (this.closed) return; // 닫으면서 이미 파일에 두었다. 저쪽이 적었더라도 다시 보내면 번호를 보고 버린다
			if (out.error && out.retry !== false) {
				this.stuck.set(row.cwd, Date.now() + REST);
				this.keep(j);
				this.ears.tell(`share-info: ${this.name} 에서 기록하지 못해 이 PC 에 두었습니다. 될 때까지 다시 보냅니다 (${out.error})`);
				continue;
			}
			this.stuck.delete(row.cwd);
			this.jobs.splice(this.jobs.indexOf(j), 1);
			if (out.error) this.refuse(row, out.error);
			if (late) {
				this.save();
				sent += out.error ? 0 : 1;
				if (!out.error) this.ears.late(row, out);
			}
			j.done?.(out);
		}
		for (const j of this.jobs) if (!j.late) this.keep(j);
		if (sent) this.ears.tell(`share-info: 밀린 기록 ${sent}개를 ${this.name} 로 보냈습니다${this.waiting ? ` (${this.waiting}개는 아직)` : ""}`, "info");
		if (sent && !this.waiting) this.ears.empty();
		this.ears.count();
		if (this.jobs.length && !this.timer) {
			this.timer = setTimeout(() => {
				this.timer = undefined;
				this.go();
			}, REST + 100);
			this.timer.unref();
		}
	}
	/** 지금 보낼 수 없는 것을 파일에 둔다. */
	private keep(j: Job) {
		if (!j.late) {
			j.late = true;
			const safe = masked(j.row);
			if (safe) j.row = safe;
			else this.bare.add(j.row);
			this.save();
		}
		const { done } = j;
		j.done = undefined;
		done?.({ kept: true });
		this.ears.count();
	}
	private save(): boolean {
		const rows = this.jobs.filter((j) => j.late && !this.bare.has(j.row)).map((j) => `${line(j.row)}\n`);
		try {
			if (!rows.length) unlinkSync(this.file);
			else {
				mkdirSync(this.dir, { recursive: true, mode: 0o700 });
				const tmp = `${this.file}.tmp`;
				writeFileSync(tmp, rows.join(""), { mode: 0o600 });
				renameSync(tmp, this.file);
			}
		} catch (e: any) {
			if (e?.code === "ENOENT" && !rows.length) return true;
			this.ears.tell(`share-info: 보내지 못한 기록을 이 PC 의 파일에 두지 못했습니다. pi 를 닫으면 사라집니다 (${String(e?.message ?? e).slice(0, 150)})`);
			return false;
		}
		return true;
	}
	/** 다시 보내도 받지 않을 것. 뒤의 것을 막지 않게 빼 두되, 말없이 버리지 않는다. */
	private refuse(row: Row, why: string) {
		const path = join(this.dir, "refused.jsonl");
		const safe = masked(row);
		try {
			if (!safe) throw new Error("비밀값을 가리지 못함");
			mkdirSync(this.dir, { recursive: true, mode: 0o700 });
			appendFileSync(path, `${line({ ...safe, refused: why, to: this.host })}\n`, { mode: 0o600 });
			this.ears.tell(`share-info: ${this.name} 이(가) 받지 않는 기록 하나를 ${path} 에 옮겨 두었습니다 (${why})`);
		} catch (e: any) {
			this.ears.tell(`share-info: ${this.name} 이(가) 받지 않는 기록 하나를 남기지 못했습니다 (${why}. ${String(e?.message ?? e).slice(0, 100)})`);
		}
	}
	/** 그만 쓴다. 잠깐 기다려 보고, 답을 받지 못한 것은 파일에 둔다. */
	async stop() {
		if (this.pumping) {
			let t: ReturnType<typeof setTimeout> | undefined;
			await Promise.race([this.pumping, new Promise((r) => (t = setTimeout(r, BYE)))]);
			clearTimeout(t);
		}
		this.closed = true;
		clearTimeout(this.timer);
		for (const j of this.jobs) this.keep(j);
		this.line.close();
		inUse().delete(this.file);
	}
}

function inUse(): Set<string> {
	return ((globalThis as any)[LIVE] ??= new Set<string>());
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

/** `ssh -p 2222 -i ~/.ssh/k -J 중간 사용자@서버` 를 이 PC 의 ssh 명령에 줄 모양으로. 모르는 옵션이 있으면 짐작하지 않는다. */
function remoteOf(command: string, cwd: string): Spot {
	const words = [...command.matchAll(/(?:[^\s'"\\]|\\.|'[^']*'|"(?:[^"\\]|\\.)*")+/g)].map((m) =>
		m[0].replace(/'([^']*)'|"((?:[^"\\]|\\.)*)"|\\(.)/g, (_all, a, b, c) => a ?? b?.replace(/\\(.)/g, "$1") ?? c),
	);
	const opts: string[] = [];
	let host = "";
	const bad = (why: string): Spot => ({ odd: `${why}: ${command.slice(0, 120)}` });
	if (words.shift() !== "ssh") return bad("연결 명령을 읽지 못했습니다");
	while (words.length) {
		const w = words.shift() as string;
		const m = /^-([pliJo])(.*)$/s.exec(w);
		if (m) {
			const v = m[2] || words.shift();
			if (!v || v.startsWith("-") || (m[1] === "p" && !/^\d+$/.test(v)) || (m[1] === "o" && !/^ProxyJump[=\s]/i.test(v))) return bad("연결 옵션을 읽지 못했습니다");
			opts.push(`-${m[1]}`, m[1] === "i" && v.startsWith("~/") ? join(homedir(), v.slice(2)) : v);
		} else if (w.startsWith("-") || host) return bad("연결 옵션을 읽지 못했습니다");
		else host = w.replace(/\[(.*)\]$/, "$1");
	}
	if (!host || !cwd.startsWith("/")) return bad(host ? `서버의 폴더를 알 수 없습니다 (${cwd})` : "서버 이름을 읽지 못했습니다");
	return { remote: { host, opts, cwd: cwd.replace(/(?<=.)\/+$/, "") } };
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
	let seat: Seat | null = null;
	let ui: ExtensionContext | null = null; // 닫힌 뒤에는 아무것도 보이지 않는다
	let boss = ""; // 이 pi 를 띄운 pi 의 세션
	let bossAt = "";
	let byAgent = false; // 사람이 아니라 다른 에이전트가 띄웠다
	let muted = false; // 사용자가 이 세션의 기록을 껐다. 어디로 옮겨도 꺼져 있다
	let leaving = false; // 이 세션이 닫히는 중
	let local = "";
	let told = "";
	let opening: object = {};
	let again = false;
	let stopped = false;
	let last: { text: string; reason: string; error: string } | null = null;
	let waiting: string[] = []; // 다음 요청 때 모델에 줄 글. 자리를 뜨면 버린다
	const closing = new Map<Promise<void>, string>(); // 마지막 답을 기다리는 줄과 그 컴퓨터
	const calls = new Map<string, { mark: Mark; at: string }>();
	// pi-ssh-remote 를 따라갈 때만
	let live = false;
	let spot: Spot | undefined; // 도구가 지금 도는 곳. 확실할 때만
	let seen = 0; // 세션의 여기까지 보았다
	let held: { prompt: string; untyped: boolean; at: number }[] = []; // 어디에서 돌지 확인될 때까지 들고 있는 요청
	let asked: typeof held = [];
	let running = false;
	let homes = new Set<string>(); // 이번 요청 동안 기록한 프로젝트
	let steps: Promise<unknown> = Promise.resolve();

	function tell(why: string, kind: "info" | "warning" = "warning") {
		if (!ui || told === why) return;
		told = why;
		ui.hasUI ? ui.ui.notify(why, kind) : console.error(why);
	}

	function show(text?: string) {
		const n = seat?.on ? seat.wire.waiting : 0;
		if (ui?.hasUI) ui.ui.setStatus(NAME, text ?? (seat?.on && !seat.nested ? `share-info 기록 중${seat.remote ? ` (${seat.remote.host})` : ""}${n ? `, 못 보낸 것 ${n}개` : ""}` : undefined));
	}

	/** 순서대로 하나씩. 자리를 뜬 뒤에 온 답은 버린다. */
	async function hook(s: Seat, event: string, body: object = {}): Promise<Out> {
		const row: Row = { agent: "pi", event_id: randomUUID(), hook_event_name: event, session_id: s.as, ...(s.nested ? { agent_id: sid } : {}), cwd: s.remote?.cwd ?? s.cwd, at: Date.now(), ...body };
		s.mine.add(row.event_id);
		if (event === "SessionStart") s.start = row.event_id as string;
		const out = await s.wire.send(row);
		if (s.gone) return {};
		if (out.lost && s.on) {
			quiet(s);
			tell(`share-info 가 이 세션을 기록하지 못합니다${s.remote ? ` (${place(s.remote)})` : ""}: ${out.lost}`);
		}
		return out;
	}

	function newWire(r: Remote | null): Wire {
		const w: Wire = new Wire(r, sid, {
			tell,
			count: () => seat?.wire === w && show(),
			// 밀렸다가 나간 것의 답. 이 자리에서 보낸 것만 듣는다: 다른 세션이나 앞 자리의 것도 같은 줄로 나간다
			late: (row, out) => {
				const s = seat;
				if (!s || s.wire !== w || s.gone || !s.mine.has(row.event_id)) return;
				if (out.shareInfo?.off && out.shareInfo.person) mute();
				else if (row.event_id === s.start) {
					began(s, out);
					s.owed = s.on;
				}
			},
			empty: () => {
				const s = seat;
				if (!s?.owed || s.wire !== w) return;
				s.owed = false; // 끊겨서 세션을 열 때 이력을 주지 못했다
				void hook(s, "SessionStart", { source: "again" }).then((out) => {
					if (out.additionalContext && !s.gone) ui?.isIdle() ? waiting.push(out.additionalContext) : say(out.additionalContext);
				});
			},
		});
		return w;
	}

	/** 서버나 이 컴퓨터의 share-info 가 이 세션을 받았다. */
	function began(s: Seat, out: Out) {
		const had = seat === s && s.mcp && s.id && s.id === out.shareInfo?.id; // 같은 프로젝트 안에서 폴더만 바꿨으면 그대로 쓴다
		s.on = Boolean(out.shareInfo && !out.shareInfo.off);
		s.id = out.shareInfo?.id ?? "";
		const m = s.on ? out.shareInfo?.mcp : null;
		if (!had || !m) unplug(s);
		if (!s.on) return show();
		process.env[PARENT] = `${sid}|${keyOf(s)}`;
		if (m && !had && typeof pi.registerMcpServer === "function") {
			const session = `pi:${sid}`;
			const cmd = s.remote ? overSsh(s.remote, ["mcp", "--project", s.remote.cwd], `SHARE_INFO_SESSION=${quote(session)} `) : [m.command, ...m.args];
			pi.registerMcpServer(NAME, {
				command: cmd[0],
				args: cmd.slice(1),
				...(s.remote ? {} : { env: { SHARE_INFO_SESSION: session } }),
				exposure: "direct",
				description: "이 저장소의 작업 이력과 지정한 지식",
			});
			s.mcp = true;
		}
		show();
	}

	/** 새로 붙인 확인 도구가 다음 물음부터 모델에 보이게 잠깐 기다린다. pi 는 첫 요청에서만 기다려 준다. */
	async function plugged() {
		for (let i = 0; i < 80 && !pi.getActiveTools().some((t) => t.startsWith("mcp__share_info__")); i++) await new Promise((r) => setTimeout(r, 100));
	}

	function unplug(s: Seat) {
		if (!s.mcp) return;
		s.mcp = false;
		try {
			pi.unregisterMcpServer(NAME);
		} catch {}
	}

	/** 이 자리에서는 더 기록하지 않는다. 이미 보낸 것과 밀린 것은 그대로 간다. */
	function quiet(s: Seat) {
		s.on = false;
		s.owed = false;
		waiting = [];
		unplug(s);
		if (process.env[PARENT]?.split("|")[0] === sid) delete process.env[PARENT];
		show();
	}

	function mute() {
		if (muted) return;
		muted = true;
		held = [];
		asked = [];
		if (seat) quiet(seat);
		if (!ui) return;
		pi.appendEntry(OFF_ENTRY, {});
		show();
		tell("share-info: 이 세션의 기록을 멈췄습니다. 다시 기록하려면 새 세션을 여세요", "info");
	}

	/** 자리를 뜬다. 앞 자리의 이력, 확인 도구, 답이 다음 자리에 섞이지 않게 모두 놓는다. */
	function leave(next?: Remote | null): Wire | undefined {
		const s = seat;
		if (!s) return undefined;
		const stay = next !== undefined && hostOf(next) === s.wire.host;
		if (s.on && !s.nested) void hook(s, "SessionEnd", { reason: "moved", ...(stay ? { to: next?.cwd ?? local } : {}) });
		seat = null;
		s.gone = true;
		s.owed = false;
		waiting = [];
		if (process.env[PARENT]?.split("|")[0] === sid) delete process.env[PARENT];
		if (stay) return s.wire;
		unplug(s);
		done(s.wire);
		return undefined;
	}

	function done(w: Wire) {
		const p: Promise<void> = w.stop().finally(() => closing.delete(p));
		closing.set(p, w.host);
	}

	async function sit(remote: Remote | null, body: object) {
		const old = seat;
		const wire = leave(remote);
		if (!wire) await Promise.all([...closing].filter(([, host]) => host === hostOf(remote)).map(([p]) => p)); // 금방 되돌아왔으면 앞의 것이 파일에 두고 간 것까지 이어받는다
		if (!ui || leaving) return;
		const inside = Boolean(boss) && boss !== sid && ui?.mode !== "tui";
		const s: Seat = { wire: wire ?? newWire(remote), remote, cwd: local, as: sid, nested: inside && bossAt === keyOf({ remote }), on: true, id: "", mcp: false, gone: false, owed: false, start: "", mine: new Set() };
		if (s.nested) s.as = boss;
		seat = s;
		if (wire && old?.mcp) [s.id, s.mcp, old.mcp] = [old.id, true, false]; // 같은 컴퓨터 안에서 옮기면, 같은 프로젝트인지 듣고 나서 정한다
		if (s.nested) return unplug(s);
		const out = await hook(s, "SessionStart", body);
		if (s.gone || !s.on) return;
		if (out.kept) {
			s.id = ""; // 어느 프로젝트인지 아직 듣지 못했다
			unplug(s);
			return show(); // 다시 연결되면 이어서 한다
		}
		began(s, out);
		const info = out.shareInfo;
		// 켜지 않은 저장소나 '기록 중지' 한 세션이면 조용히 있는다. 서버를 적어 준 사람에게는 알린다
		if (info?.person) return mute();
		if (info?.gone) tell(`share-info: ${remote ? "서버에" : "이 PC 에"} 그 폴더가 없습니다 (${place(remote)}). 기록하지 않습니다`);
		else if (info?.off) tell("share-info: 기록을 멈춘 세션입니다. 기록하려면 새 세션을 여세요", "info");
		else if (!s.on && remote && !out.error) tell(`share-info: ${place(remote)} 는 pi 기록을 켜지 않은 저장소입니다. 서버의 그 저장소에서 \`share-info init --pi --vscode\` 를 실행하면 기록합니다`);
		if (!s.on) return;
		if (out.additionalContext) waiting.push((homes.size ? `여기부터는 ${place(remote)} 의 기록입니다. 앞에 받은 이력은 다른 프로젝트의 것입니다.\n\n` : "") + out.additionalContext);
	}

	// ---- pi-ssh-remote 가 지금 어디에 붙어 있나
	/** 그 확장의 `remote` 도구. 이름이 같은 다른 배포판(@99percentpeople, `ssh_cd` 도구)은 상태를 다르게 남겨, 알아보고 멈추기만 한다. */
	function guide(): { path?: string; known: boolean } | undefined {
		const all = pi.getAllTools();
		const mine = all.find((t) => t.name === "remote" && (t.parameters as any)?.properties?.remoteCommand);
		const t = mine ?? all.find((x) => x.name === "ssh_cd");
		return t && { path: t.sourceInfo?.path, known: Boolean(mine) };
	}

	/** 도구가 지금 도는 곳을 다시 본다. said 는 요청이 돌기 시작할 때 그 확장이 시스템 글에 적은 것으로, 그 순간의 사실이다.
	 * 세션에 적힌 것은 연 뒤에 덧붙은 것만 믿는다. 앞서 적힌 것은 다시 붙지 못했어도 그대로 있다. */
	function look(ctx: ExtensionContext, said?: string[]): Spot | undefined {
		const g = guide();
		const rows = ctx.sessionManager.getEntries() as any[];
		const states = (from: number) => rows.slice(from).filter((e) => e.type === "custom" && e.customType === "pi-ssh-remote-state");
		if (!g) return (spot = { odd: "pi-ssh-remote 의 도구가 사라졌습니다" });
		if (!g.known) return (spot = { odd: "이 SSH 확장은 아직 따라갈 줄 모릅니다. 지금은 npm 의 pi-ssh-remote 만 됩니다" });
		const other = pi.getAllTools().find((t) => ["write", "edit", "bash"].includes(t.name) && t.sourceInfo?.path !== g.path);
		if (other) return (spot = { odd: `${other.name} 도구를 다른 확장(${other.sourceInfo?.path ?? "?"})이 바꿔 놓았습니다` });
		const fresh = states(seen).pop()?.data;
		seen = rows.length;
		if (fresh) spot = stateOf(fresh);
		else if (!spot && !states(0).length) spot = { remote: null }; // 이 세션에서 붙은 적이 없다
		if (!said) return spot;
		if (said.length > 1) return (spot = { odd: "연결 상태가 두 군데에 적혀 있습니다" });
		if (said.length) {
			const now = /^SSH remote: (connected|disconnected); tool routing: (remote|local)\./.exec(said[0]);
			const cmd = /^SSH command: (.*)$/m.exec(said[0]);
			const cwd = /^Remote cwd: (.*)$/m.exec(said[0]);
			if (!now) spot = { odd: "연결 상태의 모양이 바뀌었습니다" };
			else if (now[1] === "disconnected" || now[2] === "local") spot = { remote: null };
			else spot = cmd && cwd ? remoteOf(cmd[1], cwd[1]) : { odd: "연결한 서버를 읽지 못했습니다" };
		} else spot ??= { odd: "전에 붙어 있던 서버에 지금도 붙어 있는지 알 수 없습니다" };
		return spot;
	}

	/** 연결하거나 폴더를 바꾸거나 끊을 때마다 세션에 덧붙이는 것. */
	function stateOf(d: any): Spot {
		if (d?.version !== 1 || typeof d.connected !== "boolean") return { odd: "연결 상태의 모양이 바뀌었습니다" };
		return d.connected && d.routeRemoteTools !== false ? remoteOf(String(d.command ?? ""), String(d.cwd ?? "")) : { remote: null };
	}

	/** 도구가 도는 곳이 바뀌었으면 자리를 옮긴다. */
	function follow(ctx: ExtensionContext, said?: string[]): Promise<unknown> {
		const job = steps.then(async () => {
			if (!live || muted || !ui || leaving) return;
			const to = look(ctx, said);
			if (!to) return;
			if ("odd" in to) {
				leave();
				asked = []; // 어디에서 할 일인지 모르는 요청을 나중에 간 곳의 것으로 치지 않는다
				show("share-info 기록 멈춤 (위치 모름)");
				return tell(`share-info: 파일을 어느 곳에서 고치는지 알 수 없어 기록을 멈췄습니다. 분명해지면 다시 기록합니다 (${to.odd})`);
			}
			if (seat && keyOf(seat) === keyOf(to)) return;
			const first = opening;
			opening = {};
			const had = seat?.mcp ? seat.id : "";
			await sit(to.remote, "source" in first ? { ...first, at: (asked[0] ?? held[0])?.at ?? Date.now() } : { source: "moved" });
			if (!seat?.on) return;
			if (seat.mcp && seat.id !== had) await plugged();
			// 서버로 가라고 한 요청이 아직 아무 프로젝트에도 적히지 않았으면 간 곳의 것이다. 이미 적힌 요청은 옮겨 적지 않는다
			if (!homes.size) for (const b of asked.splice(0)) await submit(b, false);
			if (running) homes.add(homeOf(seat));
		});
		steps = job.catch(() => {});
		return steps;
	}

	const homeOf = (s: Seat) => `${s.wire.host}|${s.id || (s.remote?.cwd ?? s.cwd)}`;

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
	function sent(raw: string, p: string, remote: Remote | null): string {
		if (!remote) return p;
		const rest = under(p, local);
		return rest !== undefined ? posix.join(remote.cwd, rest) : raw;
	}

	pi.on("session_start", async (event, ctx) => {
		sid = ctx.sessionManager.getSessionId();
		if (owners.has(sid) && owners.get(sid) !== me) return;
		owners.set(sid, me);
		ui = ctx;
		local = resolve(ctx.cwd);
		const rows = ctx.sessionManager.getEntries() as any[];
		seen = rows.length;
		[boss = "", bossAt = ""] = (process.env[PARENT] ?? "").split("|");
		byAgent = ctx.mode !== "tui" && Boolean((boss && boss !== sid) || process.env.PI_SESSION_ID || process.env.CLAUDECODE || process.env.COPILOT_CLI);
		if (rows.some((e) => e.type === "custom" && e.customType === OFF_ENTRY)) {
			muted = true;
			return tell("share-info: 기록을 멈춘 세션입니다. 기록하려면 새 세션을 여세요", "info");
		}
		const have = event.reason === "reload" && rows.some((e) => e.type === "custom_message" && e.customType === NAME);
		opening = {
			source: have ? "reload" : event.reason === "reload" ? "again" : event.reason,
			model: ctx.model ? `${ctx.model.provider}/${ctx.model.id}` : undefined,
			parent_session: parentId(ctx.sessionManager.getHeader()?.parentSession),
		};
		live = guide() !== undefined;
		if (live) return show("share-info 대기 (첫 요청 때 위치 확인)"); // 다시 붙었는지는 요청이 돌기 시작할 때 안다
		const want = target(local);
		let remote: Remote | null = null;
		if (want) {
			const m = /^((?:[^:\s/]|\[[^\]]*\])+)(?::(.+))?$/.exec(want);
			try {
				if (!m || m[1].startsWith("-")) throw new Error(`서버 주소를 읽지 못함: ${want}`);
				remote = { host: m[1], opts: [], cwd: m[2] ?? (await where(m[1])) };
			} catch (e: any) {
				return tell(`share-info: 서버의 어느 폴더인지 알 수 없어 이 세션을 기록하지 않습니다 (${String(e?.message ?? e).slice(0, 200)})`);
			}
		}
		if (ui) await sit(remote, opening);
	});

	pi.on("input", async (event, ctx) => {
		again = false;
		if (!ui || muted || seat?.nested) return;
		// 사람이 친 글이라고 할 수 있을 때만 사람의 말로 둔다. 다른 확장이나 프로그램이 넣은 것은 아니다
		const typed = event.source === "interactive" && (ctx.mode === "tui" || (ctx.mode === "print" && !byAgent));
		const body = { prompt: event.text, untyped: !typed, at: Date.now() };
		if (OFF.test(event.text)) {
			if (seat?.on) void hook(seat, "UserPromptSubmit", body); // 저쪽에도 끄라고 알린다
			return mute();
		}
		if (live && !event.streamingBehavior) {
			held.push(body);
			return void (await follow(ctx)); // 벌써 아는 자리면 미리 옮긴다. pi 가 요청을 보내기 전에 확인 도구를 기다려 준다
		}
		if (live) {
			await follow(ctx);
			if (!seat?.on) asked.push(body);
		}
		await submit(body, Boolean(event.streamingBehavior));
	});

	async function submit(body: (typeof held)[0], now: boolean) {
		const s = seat;
		if (!s?.on || s.nested) return;
		if (live) homes.add(homeOf(s));
		const out = await hook(s, "UserPromptSubmit", body);
		if (out.shareInfo?.person) return mute();
		if (out.systemMessage && ui?.hasUI) ui.ui.notify(out.systemMessage, "info");
		if (!out.additionalContext || s.gone) return;
		if (now) say(out.additionalContext);
		else waiting.push(out.additionalContext);
	}

	const say = (content: string) => pi.sendMessage({ customType: NAME, content: HEAD + content, display: false }, { deliverAs: "steer" });

	pi.on("before_agent_start", async (event, ctx) => {
		stopped = false;
		last = null;
		calls.clear();
		if (live) {
			const said = (event.systemPromptOptions as any)?.sections?.ssh_remote_connection; // 그 확장이 먼저 불렸으면 여기서 벌써 안다
			if (typeof said === "string") await follow(ctx, [said]);
			return;
		}
		if (!waiting.length) return;
		const content = HEAD + waiting.join("\n\n");
		waiting = [];
		return { message: { customType: NAME, content, display: false } };
	});

	// 다른 확장이 시스템 글까지 다 고친 뒤라, pi-ssh-remote 가 지금 어디에 붙어 있는지 여기서 확실히 안다. 여기서 넣은 글도 첫 답 전에 모델에 간다
	pi.on("agent_start", async (_event, ctx) => {
		if (!live || muted || !ui) return;
		if (!running) homes = new Set(); // 다시 해 보거나 이어서 도는 것은 같은 요청이다
		running = true;
		const said = [...ctx.getSystemPrompt().matchAll(/<ssh_remote_connection>\n([\s\S]*?)\n<\/ssh_remote_connection>/g)].map((m) => m[1]);
		await follow(ctx, said);
		if (seat?.on) homes.add(homeOf(seat));
		const now = held.splice(0);
		if (spot && "remote" in spot) asked.push(...now);
		if (seat?.on) for (const b of asked.splice(0)) await submit(b, false);
		if (waiting.length) say(waiting.splice(0).join("\n\n"));
	});

	pi.on("tool_call", async (event, ctx) => {
		try {
			const p = (event.input as any)?.path;
			const edit = (event.toolName === "write" || event.toolName === "edit") && typeof p === "string";
			if (ui && !muted && (live || (seat?.on && edit))) calls.set(event.toolCallId, { mark: edit ? mark(pathOf(p, ctx.cwd)) : null, at: live ? keyOf(look(ctx)) : "" });
		} catch {} // 여기서 실패하면 pi 가 도구를 막는다
	});

	pi.on("tool_result", async (event, ctx) => {
		const before = calls.get(event.toolCallId);
		calls.delete(event.toolCallId);
		if (!ui || muted) return;
		if (live) await follow(ctx);
		const s = seat;
		if (!s?.on || QUIET.has(event.toolName)) return;
		let name = event.toolName;
		let input = event.input as any;
		if (live) {
			if (name === "remote" && (input?.action !== "exec" || input.cwd || !s.remote)) return waited(event);
			if (before?.at !== keyOf(s)) {
				if (before?.at !== "?") tell("share-info: 도구가 도는 동안 위치가 바뀌어, 어느 곳에서 한 일인지 알 수 없는 것을 적지 않았습니다");
				return waited(event);
			}
			if (name === "remote") [name, input] = ["bash", { command: input.remoteCommand }];
		}
		const known = name === "write" || name === "edit" || name === "read";
		let args: any = input;
		let sha: string | undefined;
		if (known) {
			if (typeof input?.path !== "string") return;
			const p = pathOf(input.path, ctx.cwd);
			if (live && /[\\/]ssh-remote-memories[\\/]/.test(p)) return; // 그 확장이 늘 PC 에 두는 제 메모
			args = { path: sent(input.path, p, s.remote) };
			if (name !== "read" && !event.isError) {
				const here = changedHere(p, before?.mark ?? null, name, input);
				if (!s.remote && here === false) return off(s, event, await hook(s, "Elsewhere", { files: [args.path] }));
				if (s.remote && here) sha = digest(p); // 폴더를 서버에서 붙여 쓰는 것이면 서버의 파일과 같다. 다르면 이 PC 의 파일만 바뀐 것
			}
		} else if (typeof input?.command === "string") args = { command: s.remote ? unwrap(input.command, s.remote.host) : input.command };
		const text = event.content.map((c: any) => (c.type === "text" ? c.text : "")).join("\n");
		const code = (event as any).structuredContent?.exit_code;
		const out = await hook(s, "PostToolUse", {
			tool_name: name,
			tool_input: args,
			tool_use_id: event.toolCallId,
			local_sha: sha,
			is_error: event.isError,
			...(typeof code === "number" ? { exit_code: code } : {}),
			tool_result: known ? "" : text.length > 9000 ? `${text.slice(0, 4000)}\n…\n${text.slice(-4000)}` : text,
		});
		if (out.shareInfo?.off) return off(s, event, out);
		return waited(event, s.gone ? undefined : out.additionalContext);
	});

	/** 도구의 결과에 덧붙여 모델에 준다. 도중에 자리를 옮겨 받은 이력이 있으면 그것도 함께. */
	function waited(event: any, text?: string) {
		const all = [...(live ? waiting.splice(0) : []), ...(text ? [text] : [])].join("\n\n");
		if (!all) return undefined;
		if (event.parentToolCallId) return void say(all); // 스크립트 안에서 부른 것이라 결과가 모델에 안 보인다
		return { content: [...event.content, { type: "text" as const, text: `[${NAME}] ${all}` }], ...(event.structuredContent === undefined ? {} : { structuredContent: event.structuredContent }) };
	}

	/** 도구가 기록하던 곳과 다른 곳의 파일을 고친다. 섞이지 않게 멈추고, 확인 도구도 거둔다. */
	function off(s: Seat, event: any, out: Out) {
		if (seat !== s) return undefined;
		quiet(s);
		if (out.systemMessage) tell(out.systemMessage);
		return waited(event, out.additionalContext);
	}

	pi.on("message_end", async (event) => {
		const m = event.message as any;
		if (m.role !== "assistant") return;
		const text = (m.content ?? []).map((c: any) => (c.type === "text" ? c.text : "")).join("\n").trim();
		last = { text, reason: m.stopReason ?? "", error: m.errorMessage ?? "" };
	});

	async function stop(ctx: ExtensionContext): Promise<Out> {
		if (live) await follow(ctx);
		if (!seat?.on || seat.nested || stopped || !last || last.reason === "aborted") return {};
		stopped = true;
		if (last.reason === "error") return hook(seat, "StopFailure", { error: last.error.slice(0, 500) });
		return hook(seat, "Stop", { last_assistant_message: homes.size > 1 ? "" : last.text, stop_hook_active: again }); // 여러 프로젝트에 걸친 답은 어느 쪽에도 적지 않는다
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
		running = false;
		asked = [];
	});

	pi.on("session_compact", async (_event, ctx) => {
		if (live) await follow(ctx);
		if (!seat?.on || seat.nested) return;
		const s = seat;
		const out = await hook(s, "SessionStart", { source: "compact" });
		if (out.additionalContext && !s.gone) say(out.additionalContext);
	});

	pi.on("session_shutdown", async (event) => {
		const s = seat;
		leaving = true;
		if (s) {
			unplug(s);
			if (s.on && !s.nested && event.reason !== "reload") void hook(s, "SessionEnd", { reason: event.reason });
			s.gone = true; // 여기서부터 오는 답은 듣지 않는다
			s.on = false;
			done(s.wire);
		}
		waiting = [];
		held = [];
		seat = null;
		show();
		await Promise.all(closing.keys());
		ui = null;
		live = false;
		if (owners.get(sid) === me) owners.delete(sid);
		if (process.env[PARENT]?.split("|")[0] === sid) delete process.env[PARENT];
	});
}
