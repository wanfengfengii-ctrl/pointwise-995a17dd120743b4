# 自然馆双镜观察台

市立自然馆的讲解员用甲乙两台显微镜展示同一次观察。讲解台汇集镜站的实际回报，观众按对照号复读两幅原图，接班人核对这堂课的触发和回看记录。样例是确定性的 8 位灰度图，无需外设或外网。

## 运行

使用 Python 3.11 标准库。在项目根目录执行以下命令。

```sh
python3 -B check_project.py
python3 -B demo.py
python3 -B -m lesson.http --data ./state --port 8000
```

`check_project.py` 是控制台提供的标准回归入口。直接使用 unittest 的完整命令是 `python3 -B -m unittest discover -s tests -t .`。演示使用独立临时目录并实际向本机 HTTP 服务发送请求。服务默认监听 `127.0.0.1`。可加 `--init-only` 只初始化，重开时使用同一个数据目录。一个数据目录由一个讲解台进程服务，进程串行办理 HTTP 和站点推进动作。`desk.sqlite3` 保存讲解台记录，`north.sqlite3`、`south.sqlite3` 各保存一镜的实拍与保管记录。初始化补齐缺失的表、默认配置和空槽，已存在的站点显示名和业务记录继续沿用。

## 一堂课

1. 讲解员开课，将 `north` 与 `south` 分别绑定为甲、乙。也可反向绑定，课程内镜序固定。活动课程独占其绑定站点。
2. 发送共同触发 T17。镜站各自落盘，讲解台按实际镜位累积进度。原触发重投沿用原轮次与实绩，并可继续派发未确认的镜位。
3. 查询校样。一镜实绩先到即可看该镜统计，随后双幅按甲乙排序。讲解员按实拍和统计选择一轮素材。
4. 以请求号申请开放回看。镜站按原片和办理任次保管具体槽中的原片。两镜保障持久成立后才能签发对照号。保障尚未查清可按原请求续办。
5. 观众领取对照。每幅图带课程、触发、镜位、实站、尺寸和原片号，灰度字节以整数数组 `gray` 表示。
6. 继续采 T18、T19。每镜的另一槽可反复采图，既有对照仍按原号读取 T17。
7. 结束对照，旧号停止供图。重复结束可补做原任次结清，迟到的准备回报按原任次处理。可再选一轮开放并结束。
8. 提交交班，按原课复领实拍与对照摘要。新课可以复用两站和触发名称。

## JSON 接口

标识符由 1–64 个 ASCII 字母、数字、点、下划线或连字符组成，首字符为字母或数字。所有 POST 请求使用 JSON，结束和交班接受空对象或空请求体。HTTP 路径中的 `{id}` 是实际课程号或对照号。返回值中的 `status` 为机器状态。

| 接口 | 输入 | 正常结果 |
| --- | --- | --- |
| `POST /lessons` | `lesson`、`mounts`。例如 `{"lesson":"L1","mounts":{"甲":"north","乙":"south"}}` | `active`，固定的 `mounts` |
| `POST /shots` | `lesson`、`trigger`、`samples`。`samples` 含甲乙两个对象，每个对象有 `width`、`height`、`gray` | `waiting`、`partial` 或 `ready`，返回 `round`、已确认 `frames` 和 `missing_mounts` |
| `GET /proof?lesson=L1&trigger=T17` | 单个 `lesson`、`trigger` | `waiting`、`partial` 或 `ready`，已确认 `frames` 各含 `counts`、`minimum`、`maximum` |
| `POST /comparisons` | `lesson`、`trigger`、`request_id` | `open` 时返回 `comparison_id` 和甲乙出处。`pending` 可按原请求续办，`missing` 为确定缺片，两者均没有对照号 |
| `GET /comparisons/{id}` | 对照号 | `open` 时返回 `images`。`ended` 时返回原出处与状态，不供图 |
| `POST /comparisons/{id}/close` | 对照号 | `ended`，可按原号重投 |
| `POST /lessons/{id}/handover` | 课程号 | `handed_over`，含按实拍轮次排列的 `observations` 和该课的 `comparisons`，重投复领原摘要 |

HTTP 200 表示办理完成或返回当前资源，202 表示实拍回报未齐或回看待核，410 表示指定原片已确认失落。400 处理错误输入，404 处理未知课程、触发、对照或路径。409 区分 `mount_conflict`、`lesson_conflict`、`lesson_closed`、`shot_conflict`、`request_conflict`、`open_conflict` 和 `unsettled`。若已开放件的保管依据或完整字节暂时无法核回，读图返回 503 `unavailable`，响应中没有部分图像。

同课至多一份开放对照。同参重投返回原对照号与出处，并报告当前生命周期。未齐的触发可登记待核请求，双镜素材齐备后同课同一时刻只推进一笔保管准备。若另一笔已在准备，后到请求可继续待核。交班前必须结束开放件。交班会收口尚未签发的办理，核对两站已提交的实际回报和仍须结清的保管，再保存摘要并解除站点占用。

## 样例与校样口径

`samples/frames.json` 给出 T17 至 T20 的输入。宽高单位为像素，灰度为 0–255 整数，行优先且无填充。字节数须等于宽乘高。空图、越界灰度、小数和布尔像素均拒收。甲图 T17 的 `[0,255,255]` 给出 0 档 1 个像素、255 档 2 个像素，其余为 0，范围 0 至 255。乙图 `[12,12,160]` 的范围为 12 至 160。不同课程、触发和镜位各有自己的原片身份，即使像素相同。灰度范围供人工选择，开放资格取决于具名实拍与持久保管。

`tests/test_observe.py` 核对计算、实际镜序、非法图像和确定性续办。`tests/test_review.py` 核对周转、保管提交前与已提交失答、确认覆盖和原请求身份。`tests/test_handover.py` 核对结束、迟到回报、交班隔离和保留原值的重复初始化。测试通过真实本机请求及可控的站点事件运行。
