# SAG2 HTTP Knowledge Service

本仓库维护一套统一的 SAG2 HTTP 服务业务源码，同时提供 AMD64 和 NVIDIA DGX Spark ARM64/CUDA 两种 Docker 构建方式。

**业务代码只有一份**：两个架构共同使用 `app/` 下的 Python 源码。架构差异仅放在 Dockerfile、Compose 文件和 GitHub Actions 构建工作流中。

## 两种架构的构建方式

在 GitHub Actions 中选择对应工作流并运行，或者向 `main` 推送涉及服务源码/构建配置的变更后自动触发：

| 架构 | Dockerfile | Compose 文件 | Actions 工作流 | Artifact |
|---|---|---|---|---|
| AMD64 / x86_64 | `Dockerfile` | `docker-compose.yml` | Build SAG2 offline AMD64 image | `sag2-http-api-linux-amd64` |
| NVIDIA DGX Spark / ARM64 | `Dockerfile.dgx-spark` | `docker-compose.dgx-spark.yml` | Build SAG2 offline DGX Spark ARM64 GPU image | `sag2-http-api-dgx-spark-linux-arm64` |

两个工作流都从 `main` 检出同一份 `app/` 业务源码。ARM64 工作流另外验证镜像架构及 CUDA-enabled PyTorch；CI 中的 HTTP 服务集成测试使用 CPU reranker fallback，实际 GPU 能力仍需在 DGX Spark 设备上验证。

## AMD64 内网部署

下载 AMD64 artifact 并解压得到 Docker TAR：

```bash
docker load -i sag2-http-api-amd64.tar
docker compose up -d
docker compose logs -f sag2
```

将 `docker-compose.yml` 一并放到部署目录。

## DGX Spark ARM64 内网部署

下载 ARM64 artifact 并解压得到 Docker TAR：

```bash
docker load -i sag2-http-api-dgx-spark-arm64.tar
docker compose -f docker-compose.dgx-spark.yml up -d
docker compose -f docker-compose.dgx-spark.yml logs -f sag2
```

将 `docker-compose.dgx-spark.yml` 一并放到部署目录。

## 环境变量

- `SAG2_PORT`：宿主机端口，默认 8080
- `SAG2_API_KEY`：可选 API 密钥；设置后请求必须携带 `X-API-Key`
- `RERANKER_DEVICE`：reranker 设备，默认 cpu

## HTTP API

- `POST /api/v1/knowledge`：新增知识
- `POST /api/v1/knowledge/batch`：批量新增
- `GET /api/v1/knowledge`：分页列表
- `GET /api/v1/knowledge/{id}`：读取知识
- `PUT /api/v1/knowledge/{id}`：修改知识
- `DELETE /api/v1/knowledge/{id}`：按知识 ID 删除单条知识
- `DELETE /api/v1/knowledge/by-source/{source}`：按 source 删除同一文档的全部知识片段
- `POST /api/v1/search`：SAG2 多跳检索
- `GET /api/v1/health`：健康状态

Java 端负责解析 PDF/Word/Excel/PPT 等文件，将解析后的文本、标题、来源和元数据通过 HTTP 提交。本服务使用 SAG2 SQLite FTS5/BM25/多跳检索流程，并加载本地 Qwen3-Reranker-0.6B。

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

- SAG2 是文本词法检索，不替代 Elasticsearch 向量检索。
- 修改/删除后从持久化知识表重建 SAG2 索引，确保旧 chunk 不残留。
- 两个架构的 GitHub Actions 都会构建对应 Docker 镜像并运行 HTTP 集成测试；测试通过后才上传离线镜像 artifact。
- ARM64 工作流的 CUDA 验证是容器内 CUDA-enabled PyTorch 构建验证，不替代在 DGX Spark 真机上的 GPU 实测。

## Spring Boot / Java 调用

示例客户端位于 `examples/java/Sag2Client.java`，使用 Spring 的 `RestClient`。在应用配置中设置：

```yaml
sag2:
  base-url: http://你的SAG2服务器地址:8080
  api-key: ""
```

上传知识时，将现有 Tika/POI 解析结果映射为 `KnowledgeRequest(title, text, source, metadata)` 调用 `create`；修改、删除分别调用 `update`、`delete`；检索调用 `search`。生产环境建议配置 `sag2.api-key`，并限制服务端口仅允许业务服务器访问。
