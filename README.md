# 镜滴 · 科普展仿雨玻片水滴形态入盒

雨纹科学馆的五名展务员给湿润形态展准备仿雨玻片。展台描边格和照片过去分开编号，拍偏后同片会得到不同形态，讲解员还容易把两个一样的玻片误装成对照。本后端用固定描边格录入合成轮廓，按少量人工标注及未标注样传播形态，冻结原片证据，再由复核人见证实例和对照片同盒。场景只有合成测量。

## 启动

```sh
cp .env.example .env
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl -fsS http://127.0.0.1:18480/health
curl -fsS http://127.0.0.1:18480/openapi.json
```

网关、后端与 PostgreSQL 使用本机 18480、19480、17980，Redis 记录 Worker 心跳。环境文件设置口令、JWT、端口和自动 seed。重复 seed 保留档案和教学盒状态。宿主配置 DATABASE_URL、REDIS_URL、JWT_SECRET、PROJECT_ID，在 backend 运行 uvicorn main:app 和 python -m core.queue_worker。backend/domain 保存业务，backend/migrations 保存表关系和约束。许可见 LICENSE。

| 账号 | 演示密码 | 工作 |
|---|---|---|
| admin | admin-hexin-demo | 建档、标参考样和见证双片教学盒 |
| operator | operator-hexin-demo | 取描边、发判形任务、装盒 |
| viewer | viewer-hexin-demo | 查参考轮廓、判形置信和入盒凭据 |

POST /auth/login 获取 Bearer 凭证。角色见 core/access.py 和迁移 001，形态枚举和待重取状态见 anchors.py、diagnosis.py 和迁移 020，盒槽角色见 boxes.py 和迁移 030。

## 展前剧本

1. 08:30 查询 GET /stations/STAGE-GL7/reference，确认 RETICLE-2 格线、六个人工锚点和三个未标注轮廓。
2. 08:40 向 POST /slides/SLIDE-D6/observations 提交 frame_ref、mount_mark、spread_mm、aspect_ratio、roundness、clipped。偏离 RETICLE-2 会被拒绝，边缘不完整的轮廓只能重采。
3. 08:50 完整样的铺展 5.2 mm、长宽比 4.65、圆度 0.19，POST /frames/{ref}/diagnosis 得到 split。另一片可得到 bead，作为对照。
4. 09:00 管理员 POST /slides/{code}/archive，填自身可信 frame_ref。同一玻片的证据固定，进一步录片会被拒绝。
5. 09:20 操作员向 POST /boxes/BOX-PAIR7/slots 填 slot 和 slide_code。分裂样进 target，凝珠样进 contrast。旧版本、未归档或类型不符的玻片不会被装。
6. 09:30 以 POST /boxes/BOX-PAIR7/witness 见证双片及各自记录。GET /boxes/BOX-PAIR7 可查原片、绘图标记和归类。已领取的玻片独占此盒。

## 标签传播

宽度除以 4、长宽比除以 2、圆度乘以 2。以固定描边格的三维量按 RBF 邻接构图，gamma 取 5，每类至少两份标注，待判样和未标注参照片共同参与半监督传播。最高置信度小于 0.60 标作 uncertain。裁失边缘的记录跳过模型，写入 recapture。归档依据一张完整且置信合格的原片，盒内同时保留两个不同形态的独立归档证据。
