# pdf2word — chuyển PDF sang Word ngay trên máy, không cần mạng

**Tiếng Việt** · [English](README.en.md)

Chuyển file PDF thành file `.docx` với **công thức toán sửa được ngay trong Word**,
giữ khổ giấy, thụt lề, cột đáp án, hình ảnh và ngắt trang. Không dùng mô hình AI,
không cần card đồ họa, không gửi file đi đâu.

## Tải về và dùng (Windows)

1. Vào trang [Releases](../../releases/latest), tải file `pdf2word.exe`.
2. Mở file vừa tải, không cần cài thêm gì. Nếu Windows báo "Windows protected your
   PC" (vì file chưa được ký số), bấm **More info** → **Run anyway**.
3. Bấm **Chọn file PDF…** (chọn được nhiều file), đợi chuyển xong rồi bấm
   **Mở thư mục kết quả**. File Word nằm cùng thư mục với file PDF.

Mỗi file có một dòng kết quả:

| Trạng thái | Ý nghĩa |
|---|---|
| `Xong` | Chuyển xong, không có cảnh báo |
| `Cần kiểm tra` | Chuyển xong, hãy xem các dòng bắt đầu bằng `!` |
| `Lỗi` | Không chuyển được, lý do ghi ở dòng `!` |

File đã có sẵn không bị ghi đè (file mới sẽ tên là `de (2).docx`).

## Làm được gì, chưa làm được gì

| Đầu vào | Kết quả |
|---|---|
| PDF xuất từ Word ("Save as PDF" / "Print to PDF") | Chuyển được |
| Phân số, căn, chỉ số, lũy thừa, hệ phương trình `{`, tiếng Việt | Thành đối tượng Word, sửa được |
| Hình ảnh trong PDF từ Word | Chép sang dạng ảnh, chữ trong ảnh không sửa được |
| Bài báo LaTeX một cột | Chuyển được (tính năng mới, nên đối chiếu lại) |
| File quét hoặc ảnh chụp | **Chưa đọc được**, có thông báo |
| Hình chìm (watermark), ảnh nền, biểu tượng nhỏ giữa dòng | **Không chép**, có thông báo |
| Hình vẽ bằng nét, bảng có viền trong PDF từ Word | **Không chép** |
| Màu chữ, màu đường dẫn | **Không giữ** |
| LaTeX hai cột, PDF từ công cụ khác | Chưa hỗ trợ / chưa thử |

Công cụ mới được phát triển và thử trên một số ít tài liệu (đề cương toán, bài giảng,
một bài báo LaTeX). Với nguồn PDF mới, hãy đối chiếu vài file đầu với bản gốc.

## Chạy từ mã nguồn

Cần Python 3.10 trở lên.

```bash
pip install -r requirements.txt

python -m pdf2word                       # mở cửa sổ
python -m pdf2word exam.pdf              # tạo exam.docx cạnh file PDF
python -m pdf2word folder/ -o out/       # cả thư mục, dùng hết các nhân CPU
```

Tự đóng gói file `dist/pdf2word.exe`:

```bash
pip install pyinstaller
pyinstaller --onefile --windowed --name pdf2word --paths . --hidden-import PIL._tkinter_finder --collect-all pypdfium2 --collect-all pypdfium2_raw pdf2word_app.py
```

## Cách hoạt động

PDF xuất từ Word vẫn giữ từng ký tự kèm vị trí, cỡ chữ và font, nên công cụ đọc
thẳng dữ liệu đó thay vì nhận dạng ảnh:

1. `pdfread.py` đọc mọi ký tự, đường kẻ mảnh và vị trí hình ảnh. Ký tự không có
   mã Unicode (chữ số nhỏ, ngoặc và căn kéo dài) được giải qua bảng `GSUB`/`MATH`
   của font nhúng trong file.
2. `layout.py` dựng lại công thức từ hình học: đường kẻ có nội dung trên và dưới là
   phân số, đường kẻ sau `√` là căn, ngoặc `{` cao gom các dòng bên cạnh.
3. `docxout.py` ghi công thức dạng OMML của Word, đặt tab đúng vị trí trong PDF,
   dùng bảng không viền cho đáp án xuống dòng theo cột và chèn hình giữa các dòng.

Bài báo LaTeX được tự nhận biết và xử lý riêng trong `pdf2word/tex/`: đọc tên ký tự
của font Type1, dựng phân số, tổng, ngoặc lớn, chuyển hình vẽ thành ảnh và bảng
booktabs thành bảng Word. Hạn chế: mới thử với một bài báo; chữ trong hình không
sửa được; file Word dùng Times New Roman và Cambria Math nên chỗ xuống dòng khác
PDF gốc.

Công cụ không dùng OCR hay mô hình nhận dạng công thức vì khi thử trên 167 công
thức, các mô hình nhỏ chạy CPU chỉ đúng hoàn toàn khoảng 64–68 %.

## Kiểm thử

```bash
python tests/compare_docx.py mau.docx ket_qua.docx               # so với file Word chuẩn
python tests/check_latex.py paper.pdf paper.docx rendered.pdf    # kiểm tra bài báo LaTeX
```

## Thư viện sử dụng

[pdfminer.six](https://github.com/pdfminer/pdfminer.six),
[fontTools](https://github.com/fonttools/fonttools),
[python-docx](https://github.com/python-openxml/python-docx),
[pypdfium2](https://github.com/pypdfium2-team/pypdfium2) và
[Pillow](https://github.com/python-pillow/Pillow), mỗi thư viện theo giấy phép riêng.

## Giấy phép

[MIT](LICENSE)
