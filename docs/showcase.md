# 项目展示页

展示页包含真实模拟界面截图、控制链路、浏览器内归一化坐标演示和文档入口。页面演示只更新浏览器中的参数，不连接 S600 或舵机。

## 本地预览

在仓库根目录启动静态服务：

```bash
python3 -m http.server 8080 --bind 127.0.0.1
```

打开 <http://127.0.0.1:8080/docs/site/>。也可以直接用浏览器打开 `docs/site/index.html`；复制按钮在部分浏览器中需要通过本地 HTTP 服务访问才可用。

## GitHub Pages

在仓库 **Settings → Pages** 中选择 **Deploy from a branch**，将来源设为 **main / (root)** 后保存。根目录的 `index.html` 会进入展示页，`.nojekyll` 保留静态资源原样发布。页面不需要 Node.js 构建或外部 API。

发布成功后的地址为 `https://sensia814.github.io/Sensia_Robotics_head1/`。仅上传源码不会自动确认 Pages 已启用，应以仓库的部署结果为准。

[GitHub 官方发布源配置说明](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)

## 修改页面

- `docs/site/index.html`：页面结构与内容。
- `docs/site/style.css`：响应式排版与配色。
- `docs/site/demo.js`：归一化坐标演示、归零和复制命令。
- `assets/readme/`：README 与展示页共用的 SVG 和模拟截图。
