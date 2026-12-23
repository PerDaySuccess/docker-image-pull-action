# SAG2 HTTP Knowledge Service (DGX Spark ARM64)

该仓库通过 GitHub Actions 在云端构建适用于 NVIDIA DGX Spark 的 `linux/arm64` CUDA Docker 镜像并导出 TAR。构建不依赖你的公司电脑安装 Docker Desktop。

## HTTP API

- `POST /api/v1/knowledge`：新增知识
- `POST /api/v1/knowledge/batch`：批量新增
- `GET /api/v1/knowledge`：分页列表
- `GET /api/v1/knowledge/{id}`：读取知识
- `PUT /api/v1/knowledge/{id}`：修改知识
- `DELETE /api/v1/knowledge/{id}`：按知识 ID 删除单条知识
- `DELETE /api/v1/knowledge/by-source/{source}`：按 source 批量删除同一文档的所有知识片段
- `POST /api/v1/search`：SAG2 多跳检索
- `GET /api/v1/health`：健康状态

Java 端负责解析 PDF/Word/Excel/PPT 等文件，将解析后的文本、标题、来源和元数据通过 HTTP 提交。本服务使用官方 SAG2 SQLite FTS5/BM25/多跳流程，并加载本地 Qwen3-Reranker-0.6B；检索不调用 Jev 云端服务。

## 构建镜像

GitHub 仓库切换到 `feature/sag2-dgx-spark-gpu` 分支，进入 Actions，运行 **Build SAG2 offline DGX Spark ARM64 GPU image**。成功后下载 artifact `sag2-http-api-dgx-spark-linux-arm64`，解压得到 Docker TAR。

## 内网部署

```bash
docker load -i sag2-http-api-dgx-spark-arm64.tar
docker compose -f docker-compose.dgx-spark.yml up -d
docker compose -f docker-compose.dgx-spark.yml logs -f sag2
```

将仓库中的 `docker-compose.dgx-spark.yml` 一并放到部署目录。数据保存在 Docker volume `sag2-data`。

环境变量：
- `SAG2_PORT`：宿主机端口，默认 8080
- `SAG2_API_KEY`：可选 API 密钥；设置后请求必须携带 `X-API-Key`
- `RERANKER_DEVICE`：默认 cpu

## API 示例

新增知识：

```bash
curl -X POST http://localhost:8080/api/v1/knowledge \
  -H 'Content-Type: application/json' \
  -d '{"title":"布隆迪法郎汇率","text":"1 BIF = ... CNY","source":"exchange-rate.xlsx","metadata":{"domain":"FX","currency":"BIF"}}'
```

按文档 ID 删除该文档对应的全部知识片段（Java 上传时将文档 ID 放在 source 字段）：

```bash
curl -X DELETE http://localhost:8080/api/v1/knowledge/by-source/10001
```

响应示例：

```json
{"source":"10001","deleted_count":12}
```

检索：

```bash
curl -X POST http://localhost:8080/api/v1/search \
  -H 'Content-Type: application/json' \
  -d '{"query":"布隆迪法郎兑人民币汇率是多少？","candidate_k":100,"seed_k":10,"max_hops":2}'
```

配置 API key 后，在请求中增加 `-H 'X-API-Key: <key>'`。

## 当前实现边界

- SAG2 是文本词法检索，不替代现有 Elasticsearch 向量检索。
- 修改/删除后从持久化知识表重建 SAG2 索引，确保旧 chunk 不残留；后续可再优化为增量更新。
- GitHub Actions 构建完成后会执行真实 HTTP 健康检查、知识写入和检索冒烟测试。测试不通过不会上传 artifact。


## Spring Boot / Java 调用

示例客户端位于 `examples/java/Sag2Client.java`，使用 Spring 的 `RestClient`。在应用配置中设置：

```yaml
sag2:
  base-url: http://你的SAG2服务器地址:8080
  api-key: ""
```

上传知识时，将现有 Tika/POI 解析结果映射为 `KnowledgeRequest(title, text, source, metadata)` 调用 `create`；修改、删除分别调用 `update`、`delete`；检索调用 `search`。生产环境建议配置 `sag2.api-key`，并限制服务端口仅允许业务服务器访问。
