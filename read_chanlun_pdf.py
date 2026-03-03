import pdfplumber

def read_pdf(file_path):
    with pdfplumber.open(file_path) as pdf:
        text = ""
        for page in pdf.pages:
            text += page.extract_text() + "\n"
    return text

if __name__ == "__main__":
    file_path = "./refers/缠论入门全指南：从分型到买卖点的实战教学 - 飞书云文档.pdf"
    content = read_pdf(file_path)
    print(content)
