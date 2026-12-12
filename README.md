# OrbitRelay · 地面站轨段回放

## 本机运行

使用 Python 3.11。在项目根目录执行下列命令。

```bash
export PYTHONPATH=src
python3 -m unittest discover -s tests -v
python3 -m orbitrelay demo
python3 -m orbitrelay demo --with-copy
python3 -m orbitrelay bench --frames 1500 --rounds 5
python3 -m orbitrelay fuzz --rounds 40 --seed 174
```

`demo` 分块接收一次模拟过站的二进制流，输出丢失帧的候选范围和渲染器实际应用的轨迹。`--with-copy` 增加一笔备份馈线输入，展示重组的包、仍然保留的主回放消费记录，以及补传所支持的轨道范围。

## 通过独立进程导入补传并读取回放

示例请使用新的 SQLite 文件。每次命令都重开这个文件。

```bash
python3 -m orbitrelay --db perigee.sqlite demo
python3 -m orbitrelay --db perigee.sqlite append examples/copy-head.json
python3 -m orbitrelay --db perigee.sqlite append examples/copy-tail.json
python3 -m orbitrelay --db perigee.sqlite repair-check examples/repair.json
python3 -m orbitrelay --db perigee.sqlite rendered examples/control.json
```

业务命令接收 JSON 路径或从标准输入读取对象。补传示例刚好在转义字节后跨进程。关于过站、时刻、计数器和源字节位置的参照系见 [数据契约](docs/SPEC.md)。

### 采用补传并交付回放

`repair-check` 只给出只读报告；要让补传真正进入渲染器供给，使用 `apply-repair`，它接受主回放 `lane`、补传 `feed`、唯一 `repair` 标识和半开帧号范围：

```bash
python3 -m orbitrelay --db perigee.sqlite apply-repair - <<'JSON'
{"pass": "perigee", "lane": "control", "repair": "perigee-copy-1",
 "feed": "backup-rf", "start": 12, "stop": 13}
JSON
```

返回值给出采用的帧、含原始双馈线字节范围的重组证据，以及可续播的 `delivery`：受影响时刻仍在未应用后缀时为 `append-suffix`（保持沿革），已被确认跨过时为 `reset-history`（新沿革、从最近有效绝对姿态重播）。随后对返回的轨道 `take` 并 `ack` 即可让恢复姿态被实际应用。同一 `repair` 请求重试读回同一次结果，复用该标识提交不同请求返回 409。

## HTTP

```bash
python3 -m orbitrelay --db perigee.sqlite serve --port 24840
curl -fsS http://127.0.0.1:24840/healthz
curl -fsS http://127.0.0.1:24840/routes
curl -fsS http://127.0.0.1:24840/v1/repair-check -H 'Content-Type: application/json' -d @examples/repair.json
curl -fsS http://127.0.0.1:24840/v1/apply-repair -H 'Content-Type: application/json' -d '{
  "pass": "perigee", "lane": "control", "repair": "perigee-copy-1",
  "feed": "backup-rf", "start": 12, "stop": 13}'
```

各 `/v1/<command>` 接收与 CLI 同一 JSON 对象。渲染器用 `take` 请求从应用游标开始的一页，由 `ack` 确认实际应用。只请求一页不会写入应用记录。

## 可选 Docker Compose

```bash
docker compose up --build -d
curl -fsS http://127.0.0.1:24840/healthz
docker compose down
```

容器数据库使用 `relay-data` 数据卷。
