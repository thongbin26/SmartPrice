# Hướng dẫn trưởng nhóm đưa starter kit lên GitHub

## 1. Chuẩn bị local
Giải nén ZIP. Mở thư mục SmartPrice_Starter trong VS Code (thư mục có README.md và pyproject.toml, không phải thư mục cha). Có thể đổi tên thư mục thành SmartPrice. Mở Terminal PowerShell tại đó.

```powershell
git --version
uv --version
uv sync --python 3.12
uv run python -m pytest -q
```

Nếu chưa có Git/uv, cài theo tài liệu chính thức (https://git-scm.com/downloads và https://docs.astral.sh/uv/getting-started/installation/). `uv sync` cần tải Python 3.12 nếu máy chưa có và dependencies nếu cache chưa có. File `uv.lock` được tạo ở bước này; commit file đó để thống nhất môi trường. Nếu cần Playwright, mỗi thành viên tự chạy `uv run playwright install chromium`.

## 2. Tạo repository
Mở https://github.com/new. Đặt tên `SmartPrice` hoặc `SmartPrice-Module3`. Nên chọn Private lúc phát triển. Không chọn tạo README, .gitignore hay license tự động vì bộ khung đã có README/.gitignore; license chọn sau nếu phù hợp quyền sử dụng nguồn. Create repository. Copy URL HTTPS của repo.

## 3. Push bộ khung
Tại thư mục SmartPrice, thay USERNAME bằng tài khoản GitHub của bạn và tên repo đúng. Nếu git yêu cầu xác minh tài khoản, dùng quy trình đăng nhập GitHub/Git Credential Manager. Không chia sẻ token.

```powershell
git init -b main
git status
git add .
git commit -m "chore: initialize SmartPrice Module 3 starter kit"
git remote add origin https://github.com/USERNAME/SmartPrice.git
git push -u origin main
git switch -c develop
git push -u origin develop
```

Kiểm tra trên GitHub có main, develop, README, docs, notebooks và pyproject.toml/uv.lock. Không commit .venv. Nếu Git chưa có thông tin người dùng, cấu hình `git config user.name "Ten cua ban"` và `git config user.email "Email GitHub"` trong repo rồi commit lại.

## 4. Mời các thành viên
Trong repo, Settings → Collaborators (hoặc Collaborators and teams) → Add people, nhập username GitHub đúng của TV2/TV3/TV4. Họ cần chấp nhận lời mời. Nếu repo thuộc tổ chức, mục quyền có thể khác. Có thể bảo vệ main/develop và yêu cầu PR nếu tài khoản/plan hỗ trợ; nếu không, thống nhất quy tắc review thủ công.

## 5. Thành viên bắt đầu
```powershell
git clone https://github.com/USERNAME/SmartPrice.git
cd SmartPrice
git switch develop
uv sync --locked
uv run python -m pytest -q
git switch -c feat/ten-nhiem-vu
```

Đọc README, DATA_SCHEMA, ML_PROTOCOL, TEAM_WORKFLOW, MILESTONES trước khi làm. TV1 xác nhận phân công và deadline; mỗi thành viên chỉ sửa file thuộc nhiệm vụ được giao. Khi hoàn tất, commit, push nhánh và tạo Pull Request vào develop.

## Trước khi giao việc
- [ ] Trưởng nhóm đã chạy `uv sync`, test và push `uv.lock`.
- [ ] 3 thành viên chấp nhận invite, clone được repo.
- [ ] Cả nhóm thống nhất schema, nguồn khảo sát, ID, split, cách chia sẻ dữ liệu và nhánh.
- [ ] Xác nhận khối lượng checkpoint ngày 10/12 và khả năng thu thập ≥1.000 mẫu với người hướng dẫn.
