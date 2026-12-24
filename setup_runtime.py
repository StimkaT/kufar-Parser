from setup_models import download,root
import zipfile
path=root/'runtime.zip'
download('https://github.com/ollama/ollama/releases/download/v0.40.25/ollama-windows-amd64.zip',path,1808745969,'200af8fb0c11526e1f35fff6302edd18908e571da77d30a228eeed49a73b0ec1')
with zipfile.ZipFile(path) as f:f.extractall(root/'runtime')
print('OK')
