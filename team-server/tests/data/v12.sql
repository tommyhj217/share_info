BEGIN TRANSACTION;
CREATE TABLE access(space INTEGER NOT NULL REFERENCES spaces, member INTEGER NOT NULL REFERENCES members, role TEXT NOT NULL CHECK(role IN ('read','write','manage','none')),
  by INTEGER REFERENCES members, changed TEXT NOT NULL, PRIMARY KEY(space, member));
INSERT INTO "access" VALUES(1,1,'manage',NULL,'2026-12-28T01:47:13+00:00');
INSERT INTO "access" VALUES(3,1,'manage',1,'2026-12-30T06:43:04+00:00');
CREATE TABLE ai_calls(id INTEGER PRIMARY KEY, at TEXT NOT NULL, member INTEGER REFERENCES members, kind TEXT NOT NULL, deployment TEXT NOT NULL,
  outcome TEXT NOT NULL CHECK(outcome IN ('ok','cut','odd','refused','lost')), input INTEGER NOT NULL, cached INTEGER NOT NULL, output INTEGER NOT NULL, reasoning INTEGER NOT NULL,
  guessed INTEGER NOT NULL, secs REAL NOT NULL);
INSERT INTO "ai_calls" VALUES(1,'2026-12-28T12:13:14+00:00',1,'session','fake-deploy','ok',1000,200,300,100,0,0.0);
INSERT INTO "ai_calls" VALUES(2,'2026-12-28T12:28:56+00:00',1,'session','fake-deploy','ok',1000,200,300,100,0,0.0);
INSERT INTO "ai_calls" VALUES(3,'2026-12-28T12:28:56+00:00',1,'session','fake-deploy','ok',1000,200,300,100,0,0.0);
CREATE TABLE changes(seq INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, member INTEGER REFERENCES members, via TEXT NOT NULL CHECK(via IN ('mcp','web','server')),
  client TEXT NOT NULL, action TEXT NOT NULL, kind TEXT NOT NULL, target INTEGER NOT NULL, before TEXT, after TEXT, note TEXT NOT NULL, undo_of INTEGER REFERENCES changes, app TEXT NOT NULL DEFAULT '');
INSERT INTO "changes" VALUES(1,'2026-12-28T01:47:13+00:00',NULL,'server','','member_add','member',1,NULL,NULL,'FAKE-가',NULL,'');
INSERT INTO "changes" VALUES(2,'2026-12-28T01:47:13+00:00',NULL,'server','','member_invite','member',1,NULL,NULL,'FAKE-가',NULL,'');
INSERT INTO "changes" VALUES(3,'2026-12-28T01:47:13+00:00',1,'web','','password_set','member',1,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(4,'2026-12-28T01:47:13+00:00',NULL,'server','','member_add','member',2,NULL,NULL,'FAKE-나',NULL,'');
INSERT INTO "changes" VALUES(5,'2026-12-28T01:47:13+00:00',NULL,'server','','member_invite','member',2,NULL,NULL,'FAKE-나',NULL,'');
INSERT INTO "changes" VALUES(6,'2026-12-28T01:47:13+00:00',2,'web','','password_set','member',2,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(7,'2026-12-28T01:47:13+00:00',1,'web','','token_issue','token',1,NULL,NULL,'fake-cli',NULL,'');
INSERT INTO "changes" VALUES(8,'2026-12-28T01:47:13+00:00',2,'web','','token_issue','token',2,NULL,NULL,'fake-cli',NULL,'');
INSERT INTO "changes" VALUES(9,'2026-12-28T01:47:13+00:00',1,'mcp','fake-cli','propose','entry',1,'{"confirmed": null, "proposed": null}','{"confirmed": null, "proposed": 1}','1판',NULL,'');
INSERT INTO "changes" VALUES(10,'2026-12-28T01:47:13+00:00',1,'web','','approve','entry',1,'{"confirmed": null, "proposed": 1}','{"confirmed": 1, "proposed": null}','1판',NULL,'');
INSERT INTO "changes" VALUES(11,'2026-12-28T01:47:13+00:00',2,'mcp','fake-cli','propose','entry',1,'{"confirmed": 1, "proposed": null}','{"confirmed": 1, "proposed": 2}','2판',NULL,'');
INSERT INTO "changes" VALUES(12,'2026-12-28T01:47:13+00:00',2,'mcp','fake-cli','propose','entry',2,'{"confirmed": null, "proposed": null}','{"confirmed": null, "proposed": 1}','1판',NULL,'');
INSERT INTO "changes" VALUES(13,'2026-12-28T01:47:13+00:00',1,'web','','approve','entry',2,'{"confirmed": null, "proposed": 1}','{"confirmed": 1, "proposed": null}','1판',NULL,'');
INSERT INTO "changes" VALUES(14,'2026-12-28T01:47:13+00:00',1,'web','','undo','entry',2,'{"confirmed": 1, "proposed": null}','{"confirmed": null, "proposed": 1}','',13,'');
INSERT INTO "changes" VALUES(15,'2026-12-28T01:47:13+00:00',2,'mcp','fake-cli','propose','entry',3,'{"confirmed": null, "proposed": null}','{"confirmed": null, "proposed": 1}','1판',NULL,'');
INSERT INTO "changes" VALUES(16,'2026-12-28T01:47:13+00:00',1,'web','','reject','entry',3,'{"confirmed": null, "proposed": 1}','{"confirmed": null, "proposed": null}','FAKE 이유',NULL,'');
INSERT INTO "changes" VALUES(17,'2026-12-28T01:47:13+00:00',1,'mcp','fake-cli','post','handover',1,'{"claimed_at": null, "claimed_by": null, "claimed_client": null, "status": "withdrawn"}','{"claimed_at": null, "claimed_by": null, "claimed_client": null, "status": "open"}','',NULL,'');
INSERT INTO "changes" VALUES(18,'2026-12-28T01:47:13+00:00',1,'mcp','fake-cli','post','handover',2,'{"claimed_at": null, "claimed_by": null, "claimed_client": null, "status": "withdrawn"}','{"claimed_at": null, "claimed_by": null, "claimed_client": null, "status": "open"}','',NULL,'');
INSERT INTO "changes" VALUES(19,'2026-12-28T01:47:13+00:00',2,'mcp','fake-cli','claim','handover',1,'{"claimed_at": null, "claimed_by": null, "claimed_client": null, "status": "open"}','{"claimed_at": "2026-12-28T01:47:13+00:00", "claimed_by": 2, "claimed_client": "fake-cli", "status": "claimed"}','',NULL,'');
INSERT INTO "changes" VALUES(20,'2026-12-28T05:01:37+00:00',1,'mcp','fake-cli','propose','entry',4,'{"confirmed": null, "proposed": null}','{"confirmed": null, "proposed": 1}','1판',NULL,'');
INSERT INTO "changes" VALUES(21,'2026-12-28T05:01:37+00:00',1,'web','','approve','entry',4,'{"confirmed": null, "proposed": 1}','{"confirmed": 1, "proposed": null}','1판',NULL,'');
INSERT INTO "changes" VALUES(22,'2026-12-28T05:01:37+00:00',1,'web','','hide','entry',4,'{"sensitive": 0}','{"sensitive": 1}','',NULL,'');
INSERT INTO "changes" VALUES(23,'2026-12-28T05:38:25+00:00',2,'mcp','fake-cli','propose','entry',5,'{"confirmed": null, "proposed": null}','{"confirmed": null, "proposed": 1}','1판',NULL,'');
INSERT INTO "changes" VALUES(24,'2026-12-28T05:38:25+00:00',1,'mcp','fake-cli','repo_add','server',0,NULL,NULL,'FAKE 과제',NULL,'');
INSERT INTO "changes" VALUES(25,'2026-12-28T05:38:25+00:00',1,'mcp','fake-cli','collect','record',1,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(26,'2026-12-28T05:38:25+00:00',1,'mcp','fake-cli','collect','decision',1,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(27,'2026-12-28T05:38:25+00:00',1,'mcp','fake-cli','collect','decision',2,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(28,'2026-12-28T05:38:25+00:00',2,'mcp','fake-cli','collect','record',2,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(29,'2026-12-28T05:38:25+00:00',2,'mcp','fake-cli','collect','decision',3,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(30,'2026-12-28T05:38:25+00:00',2,'mcp','fake-cli','collect','decision',4,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(31,'2026-12-28T05:38:25+00:00',1,'web','','share','decision',1,'{"shared": 0}','{"shared": 1}','',NULL,'');
INSERT INTO "changes" VALUES(32,'2026-12-28T05:38:25+00:00',1,'web','','share','decision',2,'{"shared": 0}','{"shared": 1}','',NULL,'');
INSERT INTO "changes" VALUES(33,'2026-12-28T05:38:25+00:00',2,'web','','share','decision',3,'{"shared": 0}','{"shared": 1}','',NULL,'');
INSERT INTO "changes" VALUES(34,'2026-12-28T05:38:25+00:00',1,'web','','confirm','decision',1,'{"state": "open"}','{"state": "confirmed"}','',NULL,'');
INSERT INTO "changes" VALUES(35,'2026-12-28T05:38:25+00:00',1,'web','','replace','decision',1,'{"replaced_by": null}','{"replaced_by": 3}','D-3 로 바뀜',NULL,'');
INSERT INTO "changes" VALUES(36,'2026-12-28T05:38:25+00:00',1,'web','','why','decision',2,'{"reason": 2}','{"reason": 5}','',NULL,'');
INSERT INTO "changes" VALUES(37,'2026-12-28T07:10:10+00:00',1,'mcp','fake','propose','entry',6,'{"confirmed": null, "proposed": null}','{"confirmed": null, "proposed": 1}','1판',NULL,'');
INSERT INTO "changes" VALUES(38,'2026-12-28T07:10:10+00:00',1,'web','','why','decision',1,'{"reason": 1}','{"reason": 6}','',NULL,'');
INSERT INTO "changes" VALUES(39,'2026-12-28T07:23:24+00:00',1,'mcp','fake','propose','entry',7,'{"confirmed": null, "proposed": null}','{"confirmed": null, "proposed": 1}','1판',NULL,'');
INSERT INTO "changes" VALUES(40,'2026-12-28T07:23:24+00:00',1,'mcp','fake','collect','record',3,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(41,'2026-12-28T07:23:24+00:00',1,'mcp','fake','revise','decision',2,'{"reason": 5, "state": "open", "wording": null}','{"reason": 7, "state": "open", "wording": 1}','',NULL,'');
INSERT INTO "changes" VALUES(42,'2026-12-28T11:58:16+00:00',1,'web','','token_issue','token',3,NULL,NULL,'fake-cli (읽고 올리기)',NULL,'');
INSERT INTO "changes" VALUES(43,'2026-12-28T11:58:16+00:00',1,'mcp','fake-cli','propose','entry',8,'{"confirmed": null, "proposed": null}','{"confirmed": null, "proposed": 1}','1판',NULL,'');
INSERT INTO "changes" VALUES(44,'2026-12-28T11:58:16+00:00',1,'mcp','fake-cli','collect','record',4,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(45,'2026-12-28T11:58:16+00:00',1,'mcp','fake-cli','collect','decision',5,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(46,'2026-12-28T12:13:14+00:00',1,'web','','token_issue','token',4,NULL,NULL,'fake-cli (읽고 올리기)',NULL,'');
INSERT INTO "changes" VALUES(47,'2026-12-28T12:13:14+00:00',1,'mcp','fake-cli','propose','entry',9,'{"confirmed": null, "proposed": null}','{"confirmed": null, "proposed": 1}','1판',NULL,'');
INSERT INTO "changes" VALUES(48,'2026-12-28T12:13:14+00:00',1,'mcp','fake-cli','collect','record',5,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(49,'2026-12-28T12:13:14+00:00',1,'mcp','fake-cli','collect','decision',6,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(50,'2026-12-28T12:28:56+00:00',1,'web','','token_issue','token',5,NULL,NULL,'fake-cli (읽고 올리기)',NULL,'');
INSERT INTO "changes" VALUES(51,'2026-12-28T12:28:56+00:00',1,'mcp','fake-cli','propose','entry',10,'{"confirmed": null, "proposed": null}','{"confirmed": null, "proposed": 1}','1판',NULL,'');
INSERT INTO "changes" VALUES(52,'2026-12-28T12:28:56+00:00',1,'mcp','fake-cli','collect','record',6,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(53,'2026-12-28T12:28:56+00:00',1,'mcp','fake-cli','collect','decision',7,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(54,'2026-12-28T12:28:56+00:00',1,'mcp','fake-cli','collect','record',7,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(55,'2026-12-28T12:28:56+00:00',1,'mcp','fake-cli','collect','decision',8,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(56,'2026-12-28T12:28:56+00:00',1,'mcp','fake-cli','collect','decision',9,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(57,'2026-12-28T12:28:56+00:00',1,'web','','task_add','task',1,'{"state": "withdrawn"}','{"state": "todo"}','',NULL,'');
INSERT INTO "changes" VALUES(58,'2026-12-28T12:28:56+00:00',1,'mcp','fake-cli','report','report',1,'{"gone": 1}','{"gone": 0}','W-1',NULL,'');
INSERT INTO "changes" VALUES(59,'2026-12-29T05:42:24+00:00',1,'web','','token_issue','token',6,NULL,NULL,'fake-cli (읽고 올리기)',NULL,'');
INSERT INTO "changes" VALUES(60,'2026-12-29T05:42:24+00:00',1,'mcp','fake-cli','propose','entry',11,'{"confirmed": null, "proposed": null}','{"confirmed": null, "proposed": 1}','1판',NULL,'');
INSERT INTO "changes" VALUES(61,'2026-12-29T05:42:24+00:00',1,'web','','task_add','task',2,'{"state": "withdrawn"}','{"state": "todo"}','',NULL,'');
INSERT INTO "changes" VALUES(62,'2026-12-29T05:42:24+00:00',1,'mcp','fake-cli','report','report',2,'{"gone": 1}','{"gone": 0}','W-2',NULL,'');
INSERT INTO "changes" VALUES(63,'2026-12-29T05:42:24+00:00',1,'mcp','fake-cli','evidence','report',2,NULL,NULL,'W-2',NULL,'');
INSERT INTO "changes" VALUES(64,'2026-12-30T01:32:04+00:00',2,'mcp','fake-cli','propose','entry',12,'{"confirmed": null, "proposed": null}','{"confirmed": null, "proposed": 1}','1판',NULL,'');
INSERT INTO "changes" VALUES(65,'2026-12-30T01:32:04+00:00',2,'mcp','fake-cli','post','handover',3,'{"claimed_at": null, "claimed_by": null, "claimed_client": null, "status": "withdrawn"}','{"claimed_at": null, "claimed_by": null, "claimed_client": null, "status": "open"}','',NULL,'');
INSERT INTO "changes" VALUES(66,'2026-12-30T01:32:04+00:00',1,'mcp','fake-cli','claim','handover',3,'{"claimed_at": null, "claimed_by": null, "claimed_client": null, "status": "open"}','{"claimed_at": "2026-12-30T01:32:04+00:00", "claimed_by": 1, "claimed_client": "fake-cli", "status": "claimed"}','',NULL,'');
INSERT INTO "changes" VALUES(67,'2026-12-30T06:43:04+00:00',1,'web','','token_issue','token',7,NULL,NULL,'fake-cli (읽고 올리기)',NULL,'');
INSERT INTO "changes" VALUES(68,'2026-12-30T06:43:04+00:00',1,'mcp','fake-cli','project_add','project',3,NULL,NULL,'FAKE 십일판 과제',NULL,'');
INSERT INTO "changes" VALUES(69,'2026-12-30T06:43:04+00:00',1,'mcp','fake-cli','work_new','work',1,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(70,'2026-12-30T06:43:04+00:00',1,'mcp','fake-cli','work_take','work',1,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(71,'2026-12-30T06:43:04+00:00',1,'mcp','fake-cli','note','note',1,'{"gone": 1}','{"gone": 0}','',NULL,'');
INSERT INTO "changes" VALUES(72,'2026-12-30T06:43:04+00:00',1,'mcp','fake-cli','note','decision',10,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(73,'2026-12-30T06:43:04+00:00',1,'mcp','fake-cli','note','decision',11,NULL,NULL,'',NULL,'');
INSERT INTO "changes" VALUES(74,'2026-12-30T06:43:04+00:00',1,'mcp','fake-cli','note','note',2,'{"gone": 1}','{"gone": 0}','',NULL,'');
INSERT INTO "changes" VALUES(75,'2026-12-30T06:43:04+00:00',1,'mcp','fake-cli','propose','entry',13,'{"confirmed": null, "proposed": null}','{"confirmed": null, "proposed": 1}','1판',NULL,'');
INSERT INTO "changes" VALUES(76,'2026-12-30T08:06:44+00:00',1,'mcp','fake-cli','note','note',3,'{"gone": 1}','{"gone": 0}','',NULL,'claude-code 1.0');
INSERT INTO "changes" VALUES(77,'2026-12-30T08:06:44+00:00',1,'mcp','fake-cli','note','note',4,'{"gone": 1}','{"gone": 0}','',NULL,'claude-code 1.0');
INSERT INTO "changes" VALUES(78,'2026-12-30T08:06:44+00:00',1,'mcp','fake-cli','work_take','work',1,NULL,NULL,'FAKE-가 · fake-cli 다음',NULL,'claude-code 1.0');
INSERT INTO "changes" VALUES(79,'2026-12-30T08:06:44+00:00',1,'web','','discard','note',4,NULL,NULL,'',NULL,'');
CREATE TABLE decisions(id INTEGER PRIMARY KEY, space INTEGER NOT NULL REFERENCES spaces, record INTEGER NOT NULL REFERENCES records, member INTEGER NOT NULL REFERENCES members, topic TEXT NOT NULL,
  what TEXT NOT NULL, what_by TEXT NOT NULL CHECK(what_by IN ('said','agreed','inferred')), reason INTEGER NOT NULL REFERENCES reasons, alternatives TEXT NOT NULL, files TEXT NOT NULL, k INTEGER NOT NULL,
  decided TEXT NOT NULL, created TEXT NOT NULL, shared INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'open' CHECK(state IN ('open','confirmed','rejected')),
  replaced_by INTEGER REFERENCES decisions, gone INTEGER NOT NULL DEFAULT 0, wording INTEGER REFERENCES wordings, entry INTEGER REFERENCES entries, kind TEXT NOT NULL DEFAULT 'decision' CHECK(kind IN ('decision','fact','tried')), proof TEXT NOT NULL DEFAULT '' CHECK(proof IN ('','check','said','note','ai')), members_only INTEGER NOT NULL DEFAULT 1, work INTEGER REFERENCES works, basis TEXT NOT NULL DEFAULT '', client TEXT NOT NULL DEFAULT '', app TEXT NOT NULL DEFAULT '', claimed INTEGER NOT NULL DEFAULT 0);
INSERT INTO "decisions" VALUES(1,1,1,1,'저장','FAKE SQLite','said',6,'[{"what": "FAKE 다른 것", "why": "", "why_by": "none"}]','["src/fake.py"]',1,'2026-12-28T05:01:00+00:00','2026-12-28T05:38:25+00:00',1,'confirmed',3,0,NULL,NULL,'decision','',0,NULL,'','','',0);
INSERT INTO "decisions" VALUES(2,1,1,1,'화면','FAKE HTML','said',7,'[{"what": "FAKE 다른 것", "why": "", "why_by": "none"}]','["src/fake.py"]',1,'2026-12-28T05:01:00+00:00','2026-12-28T05:38:25+00:00',1,'open',NULL,0,1,NULL,'decision','',0,NULL,'','','',0);
INSERT INTO "decisions" VALUES(3,1,2,2,'저장','FAKE 파일','said',3,'[{"what": "FAKE 다른 것", "why": "", "why_by": "none"}]','["src/fake.py"]',1,'2026-12-28T05:01:00+00:00','2026-12-28T05:38:25+00:00',1,'open',NULL,0,NULL,NULL,'decision','',0,NULL,'','','',0);
INSERT INTO "decisions" VALUES(4,1,2,2,'비밀 결정','FAKE 나만','said',4,'[{"what": "FAKE 다른 것", "why": "", "why_by": "none"}]','["src/fake.py"]',1,'2026-12-28T05:01:00+00:00','2026-12-28T05:38:25+00:00',0,'open',NULL,0,NULL,NULL,'decision','',0,NULL,'','','',0);
INSERT INTO "decisions" VALUES(5,1,4,1,'FAKE 시험','시험은 늘 pytest 로 돌린다','said',8,'[]','[]',1,'2026-12-28T00:30:00+00:00','2026-12-28T11:58:16+00:00',0,'open',NULL,0,NULL,NULL,'fact','',0,NULL,'','','',0);
INSERT INTO "decisions" VALUES(6,1,5,1,'저장은','저장은 yaml 로 하자','said',9,'[]','["src/store.py"]',1,'2026-12-28T00:30:00+00:00','2026-12-28T12:13:14+00:00',0,'open',NULL,0,NULL,NULL,'decision','',0,NULL,'','','',0);
INSERT INTO "decisions" VALUES(7,1,6,1,'FAKE 로그','로그는 logs 폴더에 있다','said',10,'[]','[]',1,'2026-12-28T00:30:00+00:00','2026-12-28T12:28:56+00:00',0,'open',NULL,0,NULL,NULL,'fact','',0,NULL,'','','',0);
INSERT INTO "decisions" VALUES(8,1,7,1,'저장은','저장은 yaml 로 하자','said',11,'[]','["src/store.py"]',1,'2026-12-28T00:30:00+00:00','2026-12-28T12:28:56+00:00',0,'open',NULL,0,NULL,NULL,'decision','',0,NULL,'','','',0);
INSERT INTO "decisions" VALUES(9,1,7,1,'a.py','반올림으로 맞추기','inferred',12,'[]','["a.py"]',2,'2026-12-28T00:30:00+00:00','2026-12-28T12:28:56+00:00',0,'open',NULL,0,NULL,NULL,'tried','note',0,NULL,'','','',0);
INSERT INTO "decisions" VALUES(10,3,8,1,'FAKE 표준만 쓴다','FAKE 표준만 쓴다','inferred',13,'[]','[]',0,'2026-12-30T06:43:04+00:00','2026-12-30T06:43:04+00:00',1,'open',NULL,0,NULL,NULL,'decision','',1,1,'','fake-cli','',0);
INSERT INTO "decisions" VALUES(11,3,8,1,'FAKE 안 된 것','FAKE 안 된 것','inferred',14,'[]','["src/a.py"]',0,'2026-12-30T06:43:04+00:00','2026-12-30T06:43:04+00:00',1,'open',NULL,0,NULL,NULL,'tried','',1,1,'','fake-cli','',0);
CREATE TABLE entries(id INTEGER PRIMARY KEY, space INTEGER NOT NULL REFERENCES spaces, topic TEXT NOT NULL, topic_key TEXT NOT NULL,
  confirmed INTEGER, proposed INTEGER, sensitive INTEGER NOT NULL DEFAULT 0, behind INTEGER REFERENCES entries, members_only INTEGER NOT NULL DEFAULT 1, UNIQUE(space, topic_key));
INSERT INTO "entries" VALUES(1,1,'배포 순서','배포순서',1,2,0,NULL,0);
INSERT INTO "entries" VALUES(2,2,'회의 규칙','회의규칙',NULL,1,0,NULL,0);
INSERT INTO "entries" VALUES(3,2,'거절된 글','거절된글',NULL,NULL,0,NULL,0);
INSERT INTO "entries" VALUES(4,1,'FAKE 숨긴 주제','fake숨긴주제',1,NULL,1,NULL,0);
INSERT INTO "entries" VALUES(5,2,'세 번째 판의 글','세번째판의글',NULL,1,0,NULL,0);
INSERT INTO "entries" VALUES(6,2,'FAKE 네 번째 판의 글','fake네번째판의글',NULL,1,0,NULL,0);
INSERT INTO "entries" VALUES(7,2,'FAKE 다섯 번째 판의 글','fake다섯번째판의글',NULL,1,0,NULL,0);
INSERT INTO "entries" VALUES(8,2,'FAKE 6판 글','fake6판글',NULL,1,0,NULL,0);
INSERT INTO "entries" VALUES(9,2,'FAKE 7판 글','fake7판글',NULL,1,0,NULL,0);
INSERT INTO "entries" VALUES(10,2,'FAKE 8판 글','fake8판글',NULL,1,0,NULL,0);
INSERT INTO "entries" VALUES(11,2,'FAKE 9판 글','fake9판글',NULL,1,0,NULL,0);
INSERT INTO "entries" VALUES(12,1,'FAKE 열판 주제','fake열판주제',NULL,1,0,NULL,0);
INSERT INTO "entries" VALUES(13,3,'FAKE 십일판 주제','fake십일판주제',NULL,1,0,NULL,1);
CREATE TABLE evidence(id INTEGER PRIMARY KEY, report INTEGER NOT NULL REFERENCES reports, space INTEGER NOT NULL REFERENCES spaces, member INTEGER NOT NULL REFERENCES members, client TEXT NOT NULL,
  at TEXT NOT NULL, created TEXT NOT NULL, commit_id TEXT NOT NULL, dirty INTEGER, items TEXT NOT NULL, cautions TEXT NOT NULL, UNIQUE(report, at));
INSERT INTO "evidence" VALUES(1,2,1,1,'fake-cli','2026-12-28T12:01:00+00:00','2026-12-29T05:42:24+00:00','abc1234def',0,'[{"name": "tests", "how": "run", "result": "pass", "tests": 12, "at": "2026-12-28T12:00:00+00:00", "commit": "abc1234def", "same": true, "part": false}]','[]');
CREATE TABLE handovers(id INTEGER PRIMARY KEY, project TEXT NOT NULL, summary TEXT NOT NULL, goal TEXT NOT NULL, done TEXT NOT NULL, failed TEXT NOT NULL,
  decided TEXT NOT NULL, remaining TEXT NOT NULL, member INTEGER NOT NULL REFERENCES members, client TEXT NOT NULL, created TEXT NOT NULL, masked INTEGER NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('open','claimed','withdrawn')), claimed_by INTEGER REFERENCES members, claimed_client TEXT, claimed_at TEXT, sensitive INTEGER NOT NULL DEFAULT 0, task INTEGER REFERENCES tasks, gone INTEGER NOT NULL DEFAULT 0, space INTEGER REFERENCES spaces, members_only INTEGER NOT NULL DEFAULT 1, app TEXT NOT NULL DEFAULT '',
  CHECK((status='claimed') = (claimed_by IS NOT NULL)));
INSERT INTO "handovers" VALUES(1,'FAKE 과제','FAKE 인계 1','FAKE 목표','FAKE 한 일','FAKE 실패','FAKE 정한 것','FAKE 남은 일',1,'fake-cli','2026-12-28T01:47:13+00:00',0,'claimed',2,'fake-cli','2026-12-28T01:47:13+00:00',0,NULL,0,1,0,'');
INSERT INTO "handovers" VALUES(2,'FAKE 과제','FAKE 인계 2','FAKE 목표','FAKE 한 일','FAKE 실패','FAKE 정한 것','FAKE 남은 일',1,'fake-cli','2026-12-28T01:47:13+00:00',0,'open',NULL,NULL,NULL,0,NULL,0,1,0,'');
INSERT INTO "handovers" VALUES(3,'fake과제','FAKE 과제의 인계','FAKE 목표','FAKE 한 일','FAKE 없음','FAKE 정함','FAKE 남은 일',2,'fake-cli','2026-12-30T01:32:04+00:00',0,'claimed',1,'fake-cli','2026-12-30T01:32:04+00:00',0,NULL,0,1,0,'');
CREATE TABLE imports(id INTEGER PRIMARY KEY, member INTEGER NOT NULL REFERENCES members, created TEXT NOT NULL, place TEXT NOT NULL, space INTEGER REFERENCES spaces, members_only INTEGER NOT NULL DEFAULT 1);
CREATE TABLE invites(hash TEXT PRIMARY KEY, member INTEGER NOT NULL REFERENCES members, expires TEXT NOT NULL);
CREATE TABLE members(id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE, password TEXT, active INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL);
INSERT INTO "members" VALUES(1,'FAKE-가','fake-가','64b6f7df17de348395d7e162f0fcd256$6eb618e64f1b2e807bd932ae045abda05db5754c36baaf87f1076d325d55d1e5dd4a19064171f387841f4b4d402de7722367d67d0ad55de5b76d73b0eff4068b',1,'2026-12-28T01:47:13+00:00');
INSERT INTO "members" VALUES(2,'FAKE-나','fake-나','7c9ca4325c9fcee7e0f89848c4540bb2$591e724331ed1b936fd9fab03c098709ee1743719daa3281e01a33d1533265c2d6075dcb2d363420be8f323a0e838b100a7fb3aa7117b6a0a2657e0cb67d9873',1,'2026-12-28T01:47:13+00:00');
CREATE TABLE memos(id INTEGER PRIMARY KEY, member INTEGER NOT NULL REFERENCES members, text TEXT NOT NULL, created TEXT NOT NULL, masked INTEGER NOT NULL, gone INTEGER NOT NULL DEFAULT 0);
CREATE TABLE notes(id INTEGER PRIMARY KEY, space INTEGER NOT NULL REFERENCES spaces, work INTEGER REFERENCES works, kind TEXT NOT NULL CHECK(kind IN ('progress','next','blocked','check','done')),
  text TEXT NOT NULL, why TEXT NOT NULL, basis TEXT NOT NULL, files TEXT NOT NULL, origin TEXT NOT NULL CHECK(origin IN ('person','claimed','ai')), member INTEGER NOT NULL REFERENCES members,
  via TEXT NOT NULL CHECK(via IN ('mcp','web')), client TEXT NOT NULL, app TEXT NOT NULL, at TEXT NOT NULL, created TEXT NOT NULL, masked INTEGER NOT NULL,
  state TEXT NOT NULL DEFAULT 'open' CHECK(state IN ('open','confirmed','rejected')), closed_by INTEGER REFERENCES notes, replaced_by INTEGER REFERENCES notes, gone INTEGER NOT NULL DEFAULT 0);
INSERT INTO "notes" VALUES(1,3,1,'progress','FAKE 한 일','','FAKE 근거','[]','ai',1,'mcp','fake-cli','','2026-12-30T06:43:04+00:00','2026-12-30T06:43:04+00:00',0,'open',NULL,NULL,0);
INSERT INTO "notes" VALUES(2,3,NULL,'next','FAKE 작업에 잇지 않은 글','','','[]','ai',1,'mcp','fake-cli','','2026-12-30T06:43:04+00:00','2026-12-30T06:43:04+00:00',0,'open',NULL,NULL,0);
INSERT INTO "notes" VALUES(3,3,1,'next','FAKE 12판에서 적은 남은 일','','','[]','ai',1,'mcp','fake-cli','claude-code 1.0','2026-12-30T08:06:44+00:00','2026-12-30T08:06:44+00:00',0,'open',NULL,NULL,0);
INSERT INTO "notes" VALUES(4,3,1,'progress','','','','[]','ai',1,'mcp','fake-cli','claude-code 1.0','2026-12-30T08:06:44+00:00','2026-12-30T08:06:44+00:00',0,'open',NULL,NULL,1);
CREATE TABLE pairs(a INTEGER NOT NULL REFERENCES decisions, b INTEGER NOT NULL REFERENCES decisions, verdict TEXT NOT NULL CHECK(verdict IN ('same','different')),
  member INTEGER NOT NULL REFERENCES members, created TEXT NOT NULL, PRIMARY KEY(a, b), CHECK(a < b));
CREATE TABLE proofs(id INTEGER PRIMARY KEY, work INTEGER NOT NULL REFERENCES works, space INTEGER NOT NULL REFERENCES spaces, member INTEGER NOT NULL REFERENCES members, client TEXT NOT NULL,
  at TEXT NOT NULL, created TEXT NOT NULL, commit_id TEXT NOT NULL, dirty INTEGER, items TEXT NOT NULL, cautions TEXT NOT NULL);
CREATE TABLE reasons(id INTEGER PRIMARY KEY, decision INTEGER REFERENCES decisions, why TEXT NOT NULL, why_by TEXT NOT NULL CHECK(why_by IN ('said','inferred','none')),
  member INTEGER NOT NULL REFERENCES members, created TEXT NOT NULL, record INTEGER REFERENCES records, claimed INTEGER NOT NULL DEFAULT 0);
INSERT INTO "reasons" VALUES(1,1,'FAKE 이유','said',1,'2026-12-28T05:38:25+00:00',NULL,0);
INSERT INTO "reasons" VALUES(2,2,'','none',1,'2026-12-28T05:38:25+00:00',NULL,0);
INSERT INTO "reasons" VALUES(3,3,'FAKE 다른 이유','said',2,'2026-12-28T05:38:25+00:00',NULL,0);
INSERT INTO "reasons" VALUES(4,4,'FAKE','said',2,'2026-12-28T05:38:25+00:00',NULL,0);
INSERT INTO "reasons" VALUES(5,2,'FAKE 나중에 적은 이유','said',1,'2026-12-28T05:38:25+00:00',NULL,0);
INSERT INTO "reasons" VALUES(6,1,'FAKE 다시 적은 이유','said',1,'2026-12-28T07:10:10+00:00',NULL,0);
INSERT INTO "reasons" VALUES(7,2,'FAKE 새 이유','said',1,'2026-12-28T07:23:24+00:00',3,0);
INSERT INTO "reasons" VALUES(8,5,'','none',1,'2026-12-28T11:58:16+00:00',4,0);
INSERT INTO "reasons" VALUES(9,6,'짧아서','said',1,'2026-12-28T12:13:14+00:00',5,0);
INSERT INTO "reasons" VALUES(10,7,'','none',1,'2026-12-28T12:28:56+00:00',6,0);
INSERT INTO "reasons" VALUES(11,8,'짧아서','said',1,'2026-12-28T12:28:56+00:00',7,0);
INSERT INTO "reasons" VALUES(12,9,'1원 어긋남','inferred',1,'2026-12-28T12:28:56+00:00',7,0);
INSERT INTO "reasons" VALUES(13,10,'FAKE 까닭','inferred',1,'2026-12-30T06:43:04+00:00',8,0);
INSERT INTO "reasons" VALUES(14,11,'','none',1,'2026-12-30T06:43:04+00:00',8,0);
CREATE TABLE records(id INTEGER PRIMARY KEY, space INTEGER NOT NULL REFERENCES spaces, member INTEGER NOT NULL REFERENCES members, client TEXT NOT NULL, session TEXT NOT NULL, after INTEGER NOT NULL,
  upto INTEGER NOT NULL, tool TEXT NOT NULL, started TEXT NOT NULL, ended TEXT NOT NULL, cut INTEGER NOT NULL, partial INTEGER NOT NULL, goal TEXT NOT NULL, done TEXT NOT NULL, failed TEXT NOT NULL,
  remaining TEXT NOT NULL, dropped INTEGER NOT NULL, created TEXT NOT NULL, shared INTEGER NOT NULL DEFAULT 0, gone INTEGER NOT NULL DEFAULT 0, unplaced TEXT NOT NULL DEFAULT '[]', members_only INTEGER NOT NULL DEFAULT 1, origin TEXT NOT NULL DEFAULT 'ai' CHECK(origin IN ('ai','auto')), app TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'open' CHECK(state IN ('open','confirmed','rejected')), work INTEGER REFERENCES works, blocked TEXT NOT NULL DEFAULT '[]', commits TEXT NOT NULL DEFAULT '[]', checks TEXT NOT NULL DEFAULT '[]', files TEXT NOT NULL DEFAULT '[]', masked INTEGER NOT NULL DEFAULT 0, UNIQUE(member, session, after));
INSERT INTO "records" VALUES(1,1,1,'fake-cli','fake-1',0,4,'claude-code','2026-12-28T05:00:00+00:00','2026-12-28T05:10:00+00:00',0,0,'FAKE 목표','["FAKE 한 일"]','[]','[]',0,'2026-12-28T05:38:25+00:00',0,0,'[]',0,'ai','','open',NULL,'[]','[]','[]','[]',0);
INSERT INTO "records" VALUES(2,1,2,'fake-cli','fake-2',0,4,'claude-code','2026-12-28T05:00:00+00:00','2026-12-28T05:10:00+00:00',0,0,'FAKE 목표','["FAKE 한 일"]','[]','[]',0,'2026-12-28T05:38:25+00:00',0,0,'[]',0,'ai','','open',NULL,'[]','[]','[]','[]',0);
INSERT INTO "records" VALUES(3,1,1,'fake','5555555555555555',0,1,'FAKE','2026-12-28T07:23:24+00:00','2026-12-28T07:23:24+00:00',0,0,'','[]','[]','[]',0,'2026-12-28T07:23:24+00:00',0,0,'[{"why": "FAKE 붙일 곳 없는 이유", "near": []}]',0,'ai','','open',NULL,'[]','[]','[]','[]',0);
INSERT INTO "records" VALUES(4,1,1,'fake-cli','eb9d118c042e3a8b83c6767ac992477c5a7cf931cc27d7f899127cf77c559be4',0,10,'claude-code','2026-12-28T00:00:00+00:00','2026-12-28T01:00:00+00:00',0,0,'','[]','[]','[]',0,'2026-12-28T11:58:16+00:00',0,0,'[]',0,'ai','','open',NULL,'[]','[]','[]','[]',0);
INSERT INTO "records" VALUES(5,1,1,'fake-cli','529f42708eb892acc4565ff4d5587b343956dd95b3e5f9b80887a30498339384',0,10,'claude-code','2026-12-28T00:00:00+00:00','2026-12-28T01:00:00+00:00',0,0,'저장은 yaml 로 하','[]','["확인 pytest → 실패"]','[]',1,'2026-12-28T12:13:14+00:00',0,0,'[]',0,'ai','','open',NULL,'[]','[]','[]','[]',0);
INSERT INTO "records" VALUES(6,1,1,'fake-cli','1ebcc410c20bbb8e109fdd67566e31ff25f1405be1e005dc4398ba77c2fa8594',0,10,'claude-code','2026-12-28T00:00:00+00:00','2026-12-28T01:00:00+00:00',0,0,'로그는 logs 폴더에','[]','[]','[]',0,'2026-12-28T12:28:56+00:00',0,0,'[]',0,'ai','','open',NULL,'[]','[]','[]','[]',0);
INSERT INTO "records" VALUES(7,1,1,'fake-cli','80816816d93d78e6c2bce6c944fb45b2ff1258f285932f9312d80cca2253cb86',0,10,'claude-code','2026-12-28T00:00:00+00:00','2026-12-28T01:00:00+00:00',0,0,'저장은 yaml 로 하','[]','["반올림으로 맞추기 / 까닭: 1원 어긋남"]','[]',1,'2026-12-28T12:28:56+00:00',0,0,'[]',0,'ai','','open',NULL,'[]','[]','[]','[]',0);
INSERT INTO "records" VALUES(8,3,1,'','mcp',3,0,'','','',0,0,'','[]','[]','[]',0,'2026-12-30T06:43:04+00:00',0,1,'[]',1,'ai','','open',NULL,'[]','[]','[]','[]',0);
CREATE TABLE reports(id INTEGER PRIMARY KEY, task INTEGER NOT NULL REFERENCES tasks, kind TEXT NOT NULL CHECK(kind IN ('progress','blocked','done','more','returned','refused')), text TEXT NOT NULL,
  member INTEGER NOT NULL REFERENCES members, via TEXT NOT NULL CHECK(via IN ('mcp','web')), client TEXT NOT NULL, created TEXT NOT NULL, masked INTEGER NOT NULL, gone INTEGER NOT NULL);
INSERT INTO "reports" VALUES(1,1,'done','FAKE 다 함',1,'mcp','fake-cli','2026-12-28T12:28:56+00:00',0,0);
INSERT INTO "reports" VALUES(2,2,'done','FAKE 다 했습니다',1,'mcp','fake-cli','2026-12-29T05:42:24+00:00',0,0);
CREATE TABLE repos(key TEXT PRIMARY KEY, space INTEGER NOT NULL REFERENCES spaces, member INTEGER NOT NULL REFERENCES members, created TEXT NOT NULL);
INSERT INTO "repos" VALUES('aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',1,1,'2026-12-28T05:38:25+00:00');
CREATE TABLE revisions(entry INTEGER NOT NULL REFERENCES entries, n INTEGER NOT NULL, base INTEGER, summary TEXT NOT NULL, body TEXT NOT NULL, tags TEXT NOT NULL,
  source TEXT NOT NULL, member INTEGER NOT NULL REFERENCES members, client TEXT NOT NULL, created TEXT NOT NULL, masked INTEGER NOT NULL, search TEXT NOT NULL, import INTEGER REFERENCES imports,
  PRIMARY KEY(entry, n));
INSERT INTO "revisions" VALUES(1,1,NULL,'FAKE 요약','FAKE 첫 본문

둘째 줄','배포','FAKE 문서',1,'fake-cli','2026-12-28T01:47:13+00:00',0,'배포순서배포fake요약fake첫본문둘째줄',NULL);
INSERT INTO "revisions" VALUES(1,2,1,'FAKE 요약','FAKE 고친 본문','','',2,'fake-cli','2026-12-28T01:47:13+00:00',0,'배포순서fake요약fake고친본문',NULL);
INSERT INTO "revisions" VALUES(2,1,NULL,'FAKE 요약','FAKE 회의 본문','','',2,'fake-cli','2026-12-28T01:47:13+00:00',0,'회의규칙fake요약fake회의본문',NULL);
INSERT INTO "revisions" VALUES(3,1,NULL,'FAKE 요약','FAKE 거절','','',2,'fake-cli','2026-12-28T01:47:13+00:00',0,'거절된글fake요약fake거절',NULL);
INSERT INTO "revisions" VALUES(4,1,NULL,'FAKE 요약','FAKE 숨긴 본문','','',1,'fake-cli','2026-12-28T05:01:37+00:00',0,'fake숨긴주제fake요약fake숨긴본문',NULL);
INSERT INTO "revisions" VALUES(5,1,NULL,'FAKE 요약','FAKE 본문','','',2,'fake-cli','2026-12-28T05:38:25+00:00',0,'세번째판의글fake요약fake본문',NULL);
INSERT INTO "revisions" VALUES(6,1,NULL,'FAKE 요약','FAKE 본문','','',1,'fake','2026-12-28T07:10:10+00:00',0,'fake네번째판의글fake요약fake본문',NULL);
INSERT INTO "revisions" VALUES(7,1,NULL,'FAKE 요약','FAKE 본문','','',1,'fake','2026-12-28T07:23:24+00:00',0,'fake다섯번째판의글fake요약fake본문',NULL);
INSERT INTO "revisions" VALUES(8,1,NULL,'FAKE FAKE 6판 글 요약','FAKE 본문','','',1,'fake-cli','2026-12-28T11:58:16+00:00',0,'fake6판글fakefake6판글요약fake본문',NULL);
INSERT INTO "revisions" VALUES(9,1,NULL,'FAKE FAKE 7판 글 요약','FAKE 본문','','',1,'fake-cli','2026-12-28T12:13:14+00:00',0,'fake7판글fakefake7판글요약fake본문',NULL);
INSERT INTO "revisions" VALUES(10,1,NULL,'FAKE FAKE 8판 글 요약','FAKE 본문','','',1,'fake-cli','2026-12-28T12:28:56+00:00',0,'fake8판글fakefake8판글요약fake본문',NULL);
INSERT INTO "revisions" VALUES(11,1,NULL,'FAKE FAKE 9판 글 요약','FAKE 본문','','',1,'fake-cli','2026-12-29T05:42:24+00:00',0,'fake9판글fakefake9판글요약fake본문',NULL);
INSERT INTO "revisions" VALUES(12,1,NULL,'FAKE 열판 요약','FAKE 열판 본문','','',2,'fake-cli','2026-12-30T01:32:04+00:00',0,'fake열판주제fake열판요약fake열판본문',NULL);
INSERT INTO "revisions" VALUES(13,1,NULL,'FAKE','FAKE','','',1,'fake-cli','2026-12-30T06:43:04+00:00',0,'fake십일판주제fakefake',NULL);
CREATE TABLE sends(member INTEGER NOT NULL REFERENCES members, key TEXT NOT NULL, hash TEXT NOT NULL, result TEXT NOT NULL, created TEXT NOT NULL, PRIMARY KEY(member, key));
CREATE TABLE sessions(hash TEXT PRIMARY KEY, member INTEGER NOT NULL REFERENCES members, csrf TEXT NOT NULL, expires TEXT NOT NULL);
INSERT INTO "sessions" VALUES('96f3a2f35d69d0c07ad0ae2342ec78d431e4e543a4ef484c32bcc776d85c46da',1,'UbIVJ4YuVrz7Q5eWumeBw3Yt06-glQhJ','2026-12-30T18:43:04+00:00');
CREATE TABLE sharing(member INTEGER NOT NULL REFERENCES members, space INTEGER NOT NULL REFERENCES spaces, decisions INTEGER NOT NULL DEFAULT 0, records INTEGER NOT NULL DEFAULT 0, tried INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(member, space));
CREATE TABLE spaces(id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('common','field','project')), name TEXT NOT NULL, name_key TEXT NOT NULL, field INTEGER REFERENCES spaces, open INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL DEFAULT '', summary INTEGER NOT NULL DEFAULT 0, UNIQUE(kind, name_key));
INSERT INTO "spaces" VALUES(1,'project','FAKE 과제','fake과제',NULL,1,'',0);
INSERT INTO "spaces" VALUES(2,'common','공통','공통',NULL,0,'',0);
INSERT INTO "spaces" VALUES(3,'project','FAKE 십일판 과제','fake십일판과제',NULL,0,'2026-12-30T06:43:04+00:00',0);
CREATE TABLE task_texts(id INTEGER PRIMARY KEY, task INTEGER REFERENCES tasks, title TEXT NOT NULL, body TEXT NOT NULL, project TEXT NOT NULL, source TEXT NOT NULL,
  member INTEGER NOT NULL REFERENCES members, created TEXT NOT NULL, masked INTEGER NOT NULL, space INTEGER REFERENCES spaces);
INSERT INTO "task_texts" VALUES(1,1,'FAKE 8판 할 일','','','',1,'2026-12-28T12:28:56+00:00',0,NULL);
INSERT INTO "task_texts" VALUES(2,2,'FAKE 할 일','','','',1,'2026-12-29T05:42:24+00:00',0,NULL);
CREATE TABLE tasks(id INTEGER PRIMARY KEY, text INTEGER NOT NULL REFERENCES task_texts, state TEXT NOT NULL CHECK(state IN ('withdrawn','proposed','refused','todo','doing','blocked','done','dropped')),
  priority INTEGER NOT NULL DEFAULT 2 CHECK(priority IN (1,2,3)), due TEXT, owner INTEGER REFERENCES members, offered INTEGER REFERENCES members, offered_by INTEGER REFERENCES members,
  seen INTEGER NOT NULL DEFAULT 0, ended TEXT, member INTEGER NOT NULL REFERENCES members, client TEXT NOT NULL, created TEXT NOT NULL, sensitive INTEGER NOT NULL DEFAULT 0, members_only INTEGER NOT NULL DEFAULT 1,
  CHECK((offered IS NULL) = (offered_by IS NULL)));
INSERT INTO "tasks" VALUES(1,1,'todo',2,NULL,1,NULL,NULL,0,NULL,1,'','2026-12-28T12:28:56+00:00',0,0);
INSERT INTO "tasks" VALUES(2,2,'todo',2,NULL,1,NULL,NULL,0,NULL,1,'','2026-12-29T05:42:24+00:00',0,0);
CREATE TABLE token_spaces(token INTEGER NOT NULL REFERENCES tokens, space INTEGER NOT NULL REFERENCES spaces, PRIMARY KEY(token, space));
CREATE TABLE tokens(id INTEGER PRIMARY KEY, member INTEGER NOT NULL REFERENCES members, label TEXT NOT NULL, hash TEXT NOT NULL UNIQUE,
  created TEXT NOT NULL, expires TEXT NOT NULL, last_used TEXT, revoked TEXT, scope TEXT NOT NULL DEFAULT 'write' CHECK(scope IN ('read','write')), limited INTEGER NOT NULL DEFAULT 0);
INSERT INTO "tokens" VALUES(1,1,'fake-cli','e16395da693f6a8889d573ae5855b7beb8f798788f2626a405e3a2fbe0c0c215','2026-12-28T01:47:13+00:00','2099-01-01T00:00:00+00:00','2026-12-30T06:43:04+00:00',NULL,'write',0);
INSERT INTO "tokens" VALUES(2,2,'fake-cli','615361ed8902200b8571a5410976c44600687aa260c02341798f712c948bee9b','2026-12-28T01:47:13+00:00','2099-01-01T00:00:00+00:00',NULL,NULL,'write',0);
INSERT INTO "tokens" VALUES(3,1,'fake-cli','2629af9e53367ad8ddad791d1d597468a274d4d8747a04f1a30f18eb67567b47','2026-12-28T11:58:16+00:00','2027-03-28T11:58:16+00:00',NULL,NULL,'write',0);
INSERT INTO "tokens" VALUES(4,1,'fake-cli','08d45eafde673cdc4236aeb88e5fd51430d80cf396c6d7d71c4fcd61754a2dd1','2026-12-28T12:13:14+00:00','2027-03-28T12:13:14+00:00',NULL,NULL,'write',0);
INSERT INTO "tokens" VALUES(5,1,'fake-cli','3a92292cb9372e9e188f9b151b12826afe4dfee9b1a0067b77e50f11f81bc822','2026-12-28T12:28:56+00:00','2027-03-28T12:28:56+00:00',NULL,NULL,'write',0);
INSERT INTO "tokens" VALUES(6,1,'fake-cli','d7b6adb18e427f3d84fb3ec34674a66da380a81dd1b1b28bdcae07264ab5f766','2026-12-29T05:42:24+00:00','2027-03-29T05:42:24+00:00','2026-12-29T05:42:24+00:00',NULL,'write',0);
INSERT INTO "tokens" VALUES(7,1,'fake-cli','aeda20b28957a8e7e49ef7db25ce7334f672c702aac74a0b2d0cd5380f78e46e','2026-12-30T06:43:04+00:00','2027-03-30T06:43:04+00:00',NULL,NULL,'write',0);
CREATE TABLE wordings(id INTEGER PRIMARY KEY, decision INTEGER NOT NULL REFERENCES decisions, record INTEGER NOT NULL REFERENCES records, what TEXT NOT NULL,
  what_by TEXT NOT NULL CHECK(what_by IN ('said','agreed','inferred')), alternatives TEXT NOT NULL, files TEXT NOT NULL, k INTEGER NOT NULL, decided TEXT NOT NULL, created TEXT NOT NULL);
INSERT INTO "wordings" VALUES(1,2,3,'FAKE 바꾼 결정','said','[]','["src/fake.py"]',1,'2026-12-28T07:23:24+00:00','2026-12-28T07:23:24+00:00');
CREATE TABLE works(id INTEGER PRIMARY KEY, space INTEGER NOT NULL REFERENCES spaces, title TEXT NOT NULL, goal TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'doing' CHECK(state IN ('doing','done','stopped')),
  claimed INTEGER REFERENCES notes, member INTEGER NOT NULL REFERENCES members, client TEXT NOT NULL, app TEXT NOT NULL, created TEXT NOT NULL, last TEXT NOT NULL, masked INTEGER NOT NULL,
  holder INTEGER REFERENCES members, holder_ai TEXT NOT NULL DEFAULT '', held TEXT, gone INTEGER NOT NULL DEFAULT 0);
INSERT INTO "works" VALUES(1,3,'FAKE 공통 작업','FAKE 목표','doing',NULL,1,'fake-cli','','2026-12-30T06:43:04+00:00','2026-12-30T08:06:44+00:00',0,1,'claude-code 1.0 · fake-cli','2026-12-30T08:06:44+00:00',0);
CREATE INDEX changes_target ON changes(kind, target);
CREATE TRIGGER revisions_keep BEFORE UPDATE ON revisions BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER revisions_stay BEFORE DELETE ON revisions BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER changes_keep BEFORE UPDATE ON changes BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER changes_stay BEFORE DELETE ON changes BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER handovers_stay BEFORE DELETE ON handovers BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE INDEX decisions_space ON decisions(space, shared, member);
CREATE INDEX reports_task ON reports(task, id);
CREATE TRIGGER task_texts_keep BEFORE UPDATE OF title, body, project, source, member, created ON task_texts BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER task_texts_stay BEFORE DELETE ON task_texts BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER reports_keep BEFORE UPDATE OF task, kind, text, member, via, client, created ON reports BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER reports_stay BEFORE DELETE ON reports BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER tasks_stay BEFORE DELETE ON tasks BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE INDEX wordings_decision ON wordings(decision);
CREATE INDEX ai_calls_at ON ai_calls(at);
CREATE TRIGGER ai_calls_keep BEFORE UPDATE ON ai_calls BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER ai_calls_stay BEFORE DELETE ON ai_calls BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER evidence_keep BEFORE UPDATE ON evidence BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER evidence_stay BEFORE DELETE ON evidence BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER handovers_text BEFORE UPDATE OF project, summary, goal, done, failed, decided, remaining, member, created ON handovers
  WHEN NOT (NEW.gone=1 AND NEW.project||NEW.summary||NEW.goal||NEW.done||NEW.failed||NEW.decided||NEW.remaining='' AND NEW.member=OLD.member AND NEW.created=OLD.created)
  BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER handovers_gone BEFORE UPDATE ON handovers WHEN OLD.gone=1 BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE VIEW reach AS SELECT s.id AS space, m.id AS member, coalesce(a.role,'write') AS role, (s.kind<>'project' OR a.role IS NOT NULL) AS added
  FROM spaces s CROSS JOIN members m LEFT JOIN access a ON a.space=s.id AND a.member=m.id
  WHERE m.active=1 AND (s.kind<>'project' OR a.role<>'none' OR a.role IS NULL AND s.open=1);
CREATE INDEX works_space ON works(space, state);
CREATE INDEX notes_space ON notes(space, work);
CREATE TRIGGER notes_text BEFORE UPDATE OF space, work, kind, text, why, basis, files, member, via, client, app, at, created ON notes
  WHEN NOT (NEW.gone=1 AND NEW.text||NEW.why||NEW.basis='' AND NEW.files='[]' AND NEW.member=OLD.member AND NEW.created=OLD.created AND NEW.space=OLD.space AND NEW.work IS OLD.work)
  BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER notes_gone BEFORE UPDATE ON notes WHEN OLD.gone=1 AND OLD.text='' BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER notes_stay BEFORE DELETE ON notes BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER works_text BEFORE UPDATE OF space, title, goal, member, client, app, created ON works BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER works_stay BEFORE DELETE ON works BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER proofs_keep BEFORE UPDATE ON proofs BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER proofs_stay BEFORE DELETE ON proofs BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE VIEW wrote AS SELECT space, member, created FROM records WHERE shared=1 UNION ALL SELECT space, member, created FROM decisions WHERE shared=1
  UNION ALL SELECT e.space, r.member, r.created FROM revisions r JOIN entries e ON e.id=r.entry UNION ALL SELECT space, member, created FROM handovers WHERE space IS NOT NULL
  UNION ALL SELECT space, member, created FROM task_texts WHERE space IS NOT NULL;
CREATE INDEX records_space ON records(space, ended);
DELETE FROM "sqlite_sequence";
INSERT INTO "sqlite_sequence" VALUES('changes',79);
COMMIT;
PRAGMA user_version=12;
