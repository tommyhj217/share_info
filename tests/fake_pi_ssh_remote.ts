// FAKE. 시험용 흉내: pi-ssh-remote 0.1.18 이 밖에 보이는 것만 같게 했다 (그 코드를 가져오지 않았다).
//   - 연결, 폴더 바꾸기, 연결 끊기 때마다 세션에 `pi-ssh-remote-state` 를 덧붙인다
//   - 세션을 다시 열 때 붙지 못하면 덧붙이지 않는다. 그때는 시스템 글의 ssh_remote_connection 만 맞다
//   - 도구 read·write·edit·bash 와 `remote`, 명령 `/remote`
import { spawnSync } from "node:child_process";
import { posix } from "node:path";
import { createBashTool, createEditTool, createWriteTool } from "@earendil-works/pi-coding-agent";

type Far = { command: string; cwd: string; route: boolean } | null;
const q = (s: string) => `'${s}'`;

export default function (pi: any) {
	const pc = process.cwd();
	let far: Far = null;
	let last = "";
	let ready = false;
	let odd = false;
	const ssh = (f: NonNullable<Far>, c: string, input?: string) => {
		const r = spawnSync("ssh", [...f.command.split(" ").slice(1), c], { input });
		if (r.status !== 0) throw new Error(`SSH failed ${r.status} ${r.stderr}`);
		return r.stdout;
	};
	const keep = () => ready && pi.appendEntry("pi-ssh-remote-state", far ? { version: 1, connected: true, command: far.command, cwd: far.cwd, routeRemoteTools: far.route, forwards: [] } : { version: 1, connected: false, ...(last ? { command: last } : {}) });
	const go = (command: string, cwd: string) => {
		last = command;
		odd = false;
		const next = { command, cwd: "", route: true };
		next.cwd = String(ssh(next, cwd ? `cd ${q(cwd)} && pwd -P` : "pwd -P")).trim();
		far = next;
		keep();
	};
	const cd = (to: string) => {
		if (!far) throw new Error("SSH remote is not connected");
		far.cwd = String(ssh(far, `cd ${q(far.cwd)} && cd ${q(to)} && pwd -P`)).trim();
		keep();
	};
	const bye = () => {
		far = null;
		keep();
	};
	const at = (p: string) => (far ? (p === pc ? far.cwd : p.startsWith(`${pc}/`) ? posix.join(far.cwd, p.slice(pc.length + 1)) : p) : p);
	const file = {
		readFile: async (p: string) => ssh(far!, `cat ${q(at(p))}`),
		access: async (p: string) => void ssh(far!, `test -r ${q(at(p))}`),
		writeFile: async (p: string, c: string) => void ssh(far!, `cat > ${q(at(p))}`, c),
		mkdir: async (p: string) => void ssh(far!, `mkdir -p ${q(at(p))}`),
	};
	const bash = {
		exec: async (c: string, d: string, { onData }: any) => {
			const r = spawnSync("ssh", [...far!.command.split(" ").slice(1), `cd ${q(at(d))} && ${c}`]);
			onData(r.stdout);
			onData(r.stderr);
			return { exitCode: r.status };
		},
	};
	const both = (make: any, operations: any) => {
		const here = make(pc);
		const there = make(pc, { operations });
		pi.registerTool({ ...here, execute: (...a: any[]) => (far?.route ? there : here).execute(...a) });
	};
	both(createWriteTool, file);
	both(createEditTool, file);
	both(createBashTool, bash);
	pi.registerTool({
		name: "remote",
		label: "Remote",
		description: "FAKE",
		parameters: { type: "object", properties: { action: { type: "string" }, command: { type: "string" }, cwd: { type: "string" }, remoteCommand: { type: "string" } }, required: ["action"] },
		async execute(_id: string, p: any) {
			let text = "ok";
			if (p.action === "connect") go(p.command, p.cwd ?? "");
			else if (p.action === "chdir") cd(p.cwd);
			else if (p.action === "disconnect") bye();
			else if (p.action === "exec") text = String(ssh(far!, `cd ${q(p.cwd ?? far!.cwd)} && ${p.remoteCommand}`));
			else if (p.action === "forward") {
				far!.route = false;
				keep();
			}
			return { content: [{ type: "text", text }], details: {} };
		},
	});
	pi.registerCommand("remote", {
		handler: async (args: string, ctx: any) => {
			try {
				if (args.startsWith("ssh ")) go(args, "");
				else if (args.startsWith("cd ")) cd(args.slice(3));
				else if (args === "disconnect") bye();
				else if (args === "odd") {
					odd = true; // 그 확장이 새 판에서 모양을 바꾼 것처럼
					pi.appendEntry("pi-ssh-remote-state", { version: 9 });
				}
			} catch (e: any) {
				ctx.ui.notify(String(e.message), "error");
			}
		},
	});
	pi.on("session_start", async (_e: any, ctx: any) => {
		ready = true;
		const had = ctx.sessionManager.getBranch().filter((x: any) => x.customType === "pi-ssh-remote-state").pop()?.data;
		if (!had) return;
		last = had.command ?? "";
		if (!had.connected) return;
		try {
			const next = { command: had.command, cwd: had.cwd, route: had.routeRemoteTools };
			ssh(next, "true");
			far = next;
		} catch {
			ctx.ui.notify("FAKE route not restored", "warning");
		}
	});
	pi.on("session_shutdown", async () => {
		far = null;
		ready = false;
	});
	pi.on("before_agent_start", (e: any) => {
		if (!far && !last) return;
		e.systemPromptOptions.sections.ssh_remote_connection = odd ? "FAKE new shape" : far
			? `SSH remote: connected; tool routing: ${far.route ? "remote" : "local"}.\nSSH command: ${far.command}\nRemote cwd: ${far.cwd}\nResume: remote(action="reconnect")`
			: "SSH remote: disconnected; tool routing: local.";
	});
}
