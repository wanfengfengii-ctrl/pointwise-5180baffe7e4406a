# 科学馆双屏标本比对

市自然科学馆地质展厅使用本系统发布具名标本目录，完成两屏演示，并按比对号查询演示实际使用的标本和馆藏出处。两件标本的显示值可以一样，仍分别保留身份和出处。

## 运行

仅需 Python 3.11 标准库。服务监听本机回环地址，数据库路径由操作员指定。以下命令在项目目录执行。

```sh
python3 -B check_project.py
python3 -B -m app.runtime.server demo
python3 -B -m app.runtime.server init --database exhibit.sqlite3
python3 -B -m app.runtime.server serve --database exhibit.sqlite3 --port 8765
```

重复初始化只创建缺失的表，保留原草稿、发布目录、场次、回执和领取记录。`demo` 使用独立临时数据库、固定时钟和本机 HTTP，按样例完成两次比对。断言失败时进程以非零码退出。`check_project.py` 由运行平台提供，也可直接用 `python3 -B -m unittest discover -v` 运行测试包。

## 一天的工作

1. 编目员提交方解石和文石卡片。样例中的两件标本都显示碳酸钙，出处为 G017 和 G041。
2. 展陈工作人员发布第一份目录。操作员从根页面 `/` 选择该修订并打开一场比对。
3. 操作员在左屏选方解石，在右屏选文石。每屏在自己的窗格内提交选择，再独立确认实际完成。
4. 右屏先完成。演示扣留并丢弃这次回包。此时访客按比对号仅能查到待查。工作人员可刷新原窗格，按保存的选择继续操作或领取。
5. 左屏随后完成。系统保存右、左的实际完成序和两份原出处。回包释放顺序不参与结算。
6. 访客打开工作台给出的公开结果地址。工作人员在原窗格选择重开或领取，拿到正式结果的回执。
7. 发布第二份目录并另开一场比对。原比对按号查询和领取仍使用原修订、原出处和原回执。

两屏使用同一场次的发布目录，选择两个不同的标本身份。每个屏位的选择一经受理即固定。确认通过后，系统在同一场内按有效登记顺序分配整数完成序，从 1 开始。UTC 时间保留到微秒，仅供追溯。显示值可以为空；身份、名称和出处必须完整。第一屏完成只形成内部进度，第二屏完成与正式结果、回执及场次状态一起提交。

## HTTP 接口

JSON 写入请求用 `Content-Type: application/json`。编号在路径中取正整数，JSON 中的修订号为正整数。`specimen_id` 和 `request_id` 由 1 至 80 个 ASCII 字母、数字、点、连字符或下划线组成。不同选择使用不同请求号。浏览器表单由服务端生成请求号，并把场次、修订和屏位放入各自的窗格。

| 接口 | 请求与返回 |
| --- | --- |
| I1 `POST /api/revisions/drafts` | 发送 `title`、`specimens` 和按目录顺序排列的 `members`。每件标本含 `id`、`name`、可选 `value`、`source`。出处含 `id` 和 `reference`。成员与定义一一对应，至少有一个成员。返回 `201` 和草稿。`samples/revision-1.json` 可直接作请求体。 |
| I2 `POST /api/revisions/{revision_id}/publish` | 发布指定草稿，至少需要两个成员。可发送 `{}` 或空请求体。返回 `200` 和冻结目录。`GET /api/revisions/{revision_id}` 可读已经发布的目录。 |
| I3 `POST /api/comparisons` | 发送 `revision_id`，返回 `201`、场次身份、两个空屏位、`workbench_url` 和 `public_url`。场次只能引用已发布修订。 |
| I4 `POST /api/comparisons/{comparison_id}/requests` | 发送屏位请求身份，返回 `200`、`accepted` 和原身份。同参重试返回原受理。 |
| I5 `POST /api/comparisons/{comparison_id}/completions` | 发送同一身份及 `result`。成功完成用 `completed`。记录已确认的终止故障时使用 `failed` 和 `failure`，取值为 `screen_unavailable` 或 `specimen_unavailable`。返回 `200` 和该请求的首次 `partial`、`complete` 或 `failed` 结局。 |
| I6 `GET /api/results/{comparison_id}` | 已发布返回 `200` 和完整结算。待查返回 `202` 和场次号，确认失败返回 `409` 和失败原因，未知场次返回 `404`。`GET /results/{comparison_id}` 是对应的 HTML 页面。 |
| I7 `POST /api/comparisons/{comparison_id}/reopen` | 发送原屏位请求身份。待续办返回 `202`、原身份和已有首次结局。确认失败返回 `409` 和已保存失败。成功返回 `200`、正式结果及原回执，并追加一条领取记录。 |

屏位请求身份示例适用于 I4、I5、I7。`comparison_id` 可由 URL 提供，传入时必须与 URL 一致。

```json
{"comparison_id":1,"revision_id":1,"screen_id":"right","specimen_id":"B","request_id":"show-1-right"}
```

身份或场次状态冲突返回 `409`，输入字段无效返回 `422`，未知身份返回 `404`。拒绝响应含 `error.code` 和 `error.message`。终止故障仅通过已受理请求的明确完成事件记录。超时、断线和失答可用原参数查验。首屏的 I5 重放始终返回该屏首次的 `partial` 结局，整场的正式结果可经 I6 或 I7 查看。服务返回 `503` 时可用原请求重试，本地 SQLite 的最终保存失败会回滚当次完成事务。确认失败的场次没有正式结果或成功回执。
