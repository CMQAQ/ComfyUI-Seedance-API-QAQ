FROM python:3.11-slim

WORKDIR /app

# 安装依赖
RUN pip install --no-cache-dir flask tos

# 复制服务代码
COPY server.py .

# config.json 需要通过 volume 映射挂载进来，不打入镜像
# 启动命令
CMD ["python", "server.py"]
