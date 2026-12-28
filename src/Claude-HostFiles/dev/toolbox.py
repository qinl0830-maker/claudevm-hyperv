#!/usr/bin/python3
"""Tools that all Claude sessions on this workstation share. Prepared once, kept, checked and repaired.

Everything lives in one folder of the desktop user. The Python, PATH and settings of Ubuntu stay as they are. Files come
from a fixed list with a SHA-256 for each one, over HTTPS from the Python package index and the Ubuntu archive. They are only
unpacked: nothing in them runs while they are prepared, and nothing needs administrator rights. Every version has a folder of its own, so
another version never replaces it and running work keeps what it started with."""
import base64, contextlib, csv, fcntl, hashlib, io, json, os, re, secrets, shutil, subprocess, sys, threading, time, urllib.parse, urllib.request, zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

LIST = json.loads(r"""{"sets": {
  "office": {"title": "Word、Excel、PowerPoint", "use": "python-docx, openpyxl, python-pptx", "show": ["python-docx", "openpyxl", "python-pptx"], "packages": ["python-docx", "openpyxl", "XlsxWriter", "python-pptx", "lxml", "pillow", "et-xmlfile", "typing-extensions"]},
  "pdf": {"title": "读取、拆分、生成 PDF，转成图片", "use": "pypdf, reportlab, pypdfium2", "show": ["pypdf", "reportlab", "pypdfium2"], "packages": ["pypdf", "pypdfium2", "reportlab", "pillow", "charset-normalizer"]},
  "image": {"title": "压缩、裁剪、转换图片", "use": "Pillow", "show": ["pillow"], "packages": ["pillow"]},
  "data": {"title": "分析表格、画图表", "use": "pandas, numpy, matplotlib", "show": ["pandas", "numpy", "matplotlib"], "packages": ["numpy", "pandas", "matplotlib", "contourpy", "cycler", "fonttools", "kiwisolver", "packaging", "pyparsing", "python-dateutil", "six", "pillow", "openpyxl", "et-xmlfile"]},
  "video": {"title": "剪辑、压缩、转换视频和声音", "use": "ffmpeg", "show": ["imageio-ffmpeg"], "packages": ["imageio-ffmpeg"]},
  "document": {"title": "在 Word、网页、Markdown 等格式之间转换", "use": "pandoc", "show": ["pypandoc-binary"], "packages": ["pypandoc-binary"]},
  "node": {"title": "运行和开发 JavaScript 程序", "use": "node, npm, npx", "show": ["nodejs-wheel-binaries"], "packages": ["nodejs-wheel-binaries"]},
  "archive": {"title": "7z 等压缩包", "use": "py7zr for 7z files", "show": ["py7zr"], "packages": ["py7zr", "texttable", "pycryptodomex", "brotli", "psutil", "pyppmd", "pybcj", "multivolumefile", "inflate64", "backports-zstd"]},
  "build": {"title": "编译 C 和 C++ 程序", "use": "cc, c++, make, cmake, ninja for C and C++", "show": ["ziglang", "cmake", "make"], "packages": ["ziglang", "cmake", "ninja", "make"]},
  "git": {"title": "版本管理 Git（系统里没有时）", "use": "git, only when the system has none", "show": ["git"], "packages": ["git"]}},
 "packages": {
  "backports-zstd": {"version": "1.9.0", "size": 498930, "sha256": "30d3589e6aeee6253a06333efc5452b8eef96e8f2deca6c6fea532bcf01eed32", "license": "PSF-2.0", "url": "https://files.pythonhosted.org/packages/28/93/08814055f3cfc7b94bc47480b3d01dc216f15193ac34cc03ebd13cf5150d/backports_zstd-1.9.0-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.manylinux_2_28_x86_64.whl"},
  "brotli": {"version": "1.2.1", "size": 1420478, "sha256": "4b9dd0173ca5e01d1eb307d3c184fe8c09bdc168ede560889b1018d216d38c61", "license": "MIT", "url": "https://files.pythonhosted.org/packages/b6/cc/b0b5b6b1ff4544bec3a702d5ad2e0badf22db296d16277a6ee59dabaffdc/brotli-1.2.1-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl"},
  "charset-normalizer": {"version": "3.5.3", "size": 257134, "sha256": "e5e4785d8a0adeadfbdf75f4efc357911842674651cbafd7e97f69b11ec3cbc6", "license": "MIT", "url": "https://files.pythonhosted.org/packages/67/92/6db11254f4009dd980e17473a0ee4a4b54945df4d8346af4bef8999ab85a/charset_normalizer-3.5.3-cp312-cp312-manylinux1_x86_64.manylinux_2_28_x86_64.manylinux_2_5_x86_64.whl"},
  "cmake": {"version": "4.5.1", "size": 31224463, "sha256": "05f9049726eea26e73392069898c454035e0e27b81a0b17bbaab92250e38fe08", "license": "Apache-2.0 AND BSD-3-Clause", "url": "https://files.pythonhosted.org/packages/5c/ca/22ec0453672516eea31f2fc245505b7aef435e5b4b9d76a08b846fafc0c9/cmake-4.5.1-py3-none-manylinux2014_x86_64.manylinux_2_17_x86_64.whl"},
  "contourpy": {"version": "1.4.0", "size": 383243, "sha256": "875f42444c9cf48d56f724f2637e60d0f73b3b12c9041e1484580a233edf9591", "license": "BSD-3-Clause", "url": "https://files.pythonhosted.org/packages/78/f9/b6831508960d559581c448532ba4df312217072975486dbf2b24fcc5b76f/contourpy-1.4.0-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl"},
  "cycler": {"version": "0.12.1", "size": 8321, "sha256": "85cef7cff222d8644161529808465972e51340599459b8ac3ccbac5a854e0d30", "license": "BSD License", "url": "https://files.pythonhosted.org/packages/e7/05/c19819d5e3d95294a6f5947fb9b9629efb316b96de511b418c53d245aae6/cycler-0.12.1-py3-none-any.whl"},
  "et-xmlfile": {"version": "2.0.0", "size": 18059, "sha256": "7a91720bc756843502c3b7504c77b8fe44217c85c537d85037f0f536151b2caa", "license": "MIT License", "url": "https://files.pythonhosted.org/packages/c1/8b/5fe2cc11fee489817272089c4203e679c63b570a5aaeb18d852ae3cbba6a/et_xmlfile-2.0.0-py3-none-any.whl"},
  "fonttools": {"version": "4.69.1", "size": 6740113, "sha256": "b5d90b9fac1989a85661c3e4b2a9d482f98b62b7fdc817178f117a26e7329118", "license": "MIT", "url": "https://files.pythonhosted.org/packages/ba/5e/f81d7eb69048a5216b28b32f24c85f4ec6d3502cef7e2ebcb968b6a8e1fb/fonttools-4.69.1-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl"},
  "git": {"version": "2.43.0", "size": 3673594, "sha256": "664e394169ca5f1643b096059cf45169e360ced9e96ed378465dd03d47309074", "license": "GPL-2.0-only", "url": "https://archive.ubuntu.com/ubuntu/pool/main/g/git/git_2.43.0-1ubuntu7_amd64.deb"},
  "imageio-ffmpeg": {"version": "0.8.2", "size": 67998765, "sha256": "4749aa8d7c46c0c194373e97d0dba0b8cee66cd1c4fcea84a91ac37d46f79dc1", "license": "BSD License", "url": "https://files.pythonhosted.org/packages/5d/14/3b70aad546d18016d41ab45f41046ea0ab857a9b353fdf12f3f07a7a6f15/imageio_ffmpeg-0.8.2-py3-none-manylinux_2_28_x86_64.whl"},
  "inflate64": {"version": "1.0.4", "size": 100594, "sha256": "62d1aac3aba094ae42e27ce7581b414c90f218248be0953b6aeb11a127225e5d", "license": "GNU Lesser General Public License v2 or later (LGPLv2+)", "url": "https://files.pythonhosted.org/packages/37/00/1a2351a85d36b26c5b2b8cfbb37ad86084c98f592dd7590f8577d8b33993/inflate64-1.0.4-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.manylinux_2_28_x86_64.whl"},
  "kiwisolver": {"version": "1.5.1", "size": 1477929, "sha256": "34633ecf50d16187ab8e5528b7a2530f2feb4e23f300db4672538b51cfc5cd38", "license": "BSD License", "url": "https://files.pythonhosted.org/packages/fc/f4/dadfec469313c7f428efa7e84b4aba9732f813c13ea7131a24b7b008ef57/kiwisolver-1.5.1-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl"},
  "lxml": {"version": "6.2.1", "size": 5114015, "sha256": "dbddc40890ba9aa021709f81f74ece3af741cdcc49c2e385822c455695ad37d8", "license": "BSD-3-Clause", "url": "https://files.pythonhosted.org/packages/63/88/924e0dc08694237ebc66e2ac79b20900a9aa86954bf9ee789ead8d24ed7d/lxml-6.2.1-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl"},
  "make": {"version": "4.3", "size": 179752, "sha256": "1fe6a815b56c7b6e9ce4086a363f09444bbd0a0d30e230c453d0b78e44b57a99", "license": "GPL-3.0-or-later", "url": "https://archive.ubuntu.com/ubuntu/pool/main/m/make-dfsg/make_4.3-4.1build2_amd64.deb"},
  "matplotlib": {"version": "3.11.2", "size": 9860353, "sha256": "df4f7784aca81a94f254c0a2767d592ee25f407e488f5fa7203e51093fb6ca27", "license": "Python Software Foundation License", "url": "https://files.pythonhosted.org/packages/b8/90/2b3fd67ee273163faeda6d514be70b5596eaa0fd77b60ffc294ad0b34f5f/matplotlib-3.11.2-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl"},
  "multivolumefile": {"version": "0.2.3", "size": 17037, "sha256": "237f4353b60af1703087cf7725755a1f6fcaeeea48421e1896940cd1c920d678", "license": "GNU Lesser General Public License v2 or later (LGPLv2+)", "url": "https://files.pythonhosted.org/packages/22/31/ec5f46fd4c83185b806aa9c736e228cb780f13990a9cf4da0beb70025fcc/multivolumefile-0.2.3-py3-none-any.whl"},
  "ninja": {"version": "1.13.2", "size": 183365, "sha256": "65a24341b5ac09fcadcc37082660be40a94174e51a937fabf6e2cae26225fa2c", "license": "Apache-2.0", "url": "https://files.pythonhosted.org/packages/6e/53/ebfed7b689c338dd8ebeec9c0730c8d56821292f14e2536e5f3ef1a05744/ninja-1.13.2-py3-none-manylinux2014_x86_64.manylinux_2_17_x86_64.whl"},
  "nodejs-wheel-binaries": {"version": "24.19.0", "size": 61123607, "sha256": "4196a947bcc883f2003ab101762d729f3e99b5e86b75bd09151563403e2eceb8", "license": "MIT License", "url": "https://files.pythonhosted.org/packages/f4/89/6631d0982353da1bb7bc00bb1988f702822c62b42634f57999ee53b5c337/nodejs_wheel_binaries-24.19.0-py2.py3-none-manylinux_2_28_x86_64.whl"},
  "numpy": {"version": "2.5.5", "size": 15720599, "sha256": "704d819265e5d1064d932968e9ee85fff2103ccc78c05b878c06943ba27b8507", "license": "BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0", "url": "https://files.pythonhosted.org/packages/99/61/522b973ba38987b22a4a71beaed2ea6ac9fd4f687baaa2bc9a45100625e0/numpy-2.5.5-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl"},
  "openpyxl": {"version": "3.1.5", "size": 250910, "sha256": "5282c12b107bffeef825f4617dc029afaf41d0ea60823bbb665ef3079dc79de2", "license": "MIT License", "url": "https://files.pythonhosted.org/packages/c0/da/977ded879c29cbd04de313843e76868e6e13408a94ed6b987245dc7c8506/openpyxl-3.1.5-py2.py3-none-any.whl"},
  "packaging": {"version": "26.4", "size": 140049, "sha256": "81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2", "license": "Apache-2.0 OR BSD-2-Clause", "url": "https://files.pythonhosted.org/packages/ba/7b/5504f91c9c2733f693d7759e50ede5d27119d4da7e5836c46d3b5ff81d56/packaging-26.4-py3-none-any.whl"},
  "pandas": {"version": "3.1.2", "size": 12029019, "sha256": "fd9db4e343bdea7949c1daa8c532839ebf3ab00176b435b51cd8528af1e3d045", "license": "BSD-3-Clause", "url": "https://files.pythonhosted.org/packages/b3/23/bbcf4ce35c6d19c4b124a988bb7826ce524725468c714e2c25509809cecc/pandas-3.1.2-cp312-cp312-manylinux_2_24_x86_64.manylinux_2_28_x86_64.whl"},
  "pillow": {"version": "13.0.0", "size": 7144542, "sha256": "42d63be3af4f9b951b199b0a9d23365d37ab14687e6d77b74940432c8515c4ca", "license": "MIT-CMU", "url": "https://files.pythonhosted.org/packages/e6/99/fdf65cc539e266ab93546c261bdf98411fe165c6e4e13f9dbf597097192b/pillow-13.0.0-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl"},
  "pip": {"version": "26.3.1", "size": 1951159, "sha256": "5a08f47025d7d2502ca1434017098ba9ad26ab253cbfde8065aa4accc0d22afb", "license": "MIT", "url": "https://files.pythonhosted.org/packages/81/58/267b69da183283de67d6f1567dca30b7725f556a5a96451a096e426097e4/pip-26.3.1-py3-none-any.whl"},
  "psutil": {"version": "7.2.2", "size": 155560, "sha256": "076a2d2f923fd4821644f5ba89f059523da90dc9014e85f8e45a5774ca5bc6f9", "license": "BSD-3-Clause", "url": "https://files.pythonhosted.org/packages/b5/70/5d8df3b09e25bce090399cf48e452d25c935ab72dad19406c77f4e828045/psutil-7.2.2-cp36-abi3-manylinux2010_x86_64.manylinux_2_12_x86_64.manylinux_2_28_x86_64.whl"},
  "py7zr": {"version": "1.1.4", "size": 75484, "sha256": "f6f868a457a6bd485b78d26e619045718bcd0b7720a6bf97d5fe86a1523423e8", "license": "LGPL-2.1-or-later", "url": "https://files.pythonhosted.org/packages/96/bd/72bace0bf4025af8ab4bf972394fab466d4b565cdbea805281fbee9a8dbc/py7zr-1.1.4-py3-none-any.whl"},
  "pybcj": {"version": "1.0.8", "size": 52332, "sha256": "a50b58f9b9d9978c55e3219b6816a1021a778b028a810b36aa754407591cb5ae", "license": "LGPL-2.1-or-later", "url": "https://files.pythonhosted.org/packages/76/59/5629811698e6cfaea6cf159cf86fa471904ceb60448dc8b80233bba2e392/pybcj-1.0.8-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.manylinux_2_28_x86_64.whl"},
  "pycryptodomex": {"version": "3.24.2", "size": 2280278, "sha256": "e340408a601003f235b50117cd16f87b2a5b4760765aafe93340eeaadeb0414d", "license": "BSD License", "url": "https://files.pythonhosted.org/packages/05/18/38963ed164a09e2de52f2f8308937254bb7c1ec42ef6a9873d793c62f1bd/pycryptodomex-3.24.2-cp37-abi3-manylinux2014_x86_64.manylinux_2_17_x86_64.whl"},
  "pypandoc-binary": {"version": "1.17", "size": 34460960, "sha256": "d6b620b21c9374e3e48aabd518492bf0776b148442ee28816f6aaf52da3d4387", "license": "MIT", "url": "https://files.pythonhosted.org/packages/f4/27/ac1078239aae14b94c51975b7f46ad8e099e47d7ae26c175a5486b1c0099/pypandoc_binary-1.17-py3-none-manylinux1_x86_64.manylinux_2_28_x86_64.manylinux_2_5_x86_64.whl"},
  "pyparsing": {"version": "3.3.4", "size": 124815, "sha256": "908d480b884e4c8418067f47abf4c4a90ac920b2b4e9436d6ca18080337b2dac", "license": "MIT", "url": "https://files.pythonhosted.org/packages/ec/8b/ce4d6756098c77d74e9a6d7c9c3f705d72c66f9e05f4af7a0305c6a2dbb3/pyparsing-3.3.4-py3-none-any.whl"},
  "pypdf": {"version": "7.4.2", "size": 441183, "sha256": "50c057d2928b337757944aff50d9da4f72666381f9f94f3684f490f1380bd3f7", "license": "BSD-3-Clause", "url": "https://files.pythonhosted.org/packages/22/9e/d1dfa9f3fe72390050fff365c34137aab93f9d46771046fdd33ba0281ada/pypdf-7.4.2-py3-none-any.whl"},
  "pypdfium2": {"version": "5.16.0", "size": 4119012, "sha256": "0e3db86fab2a61f32fee081bad893fd7935bf2ff48f1dadd4d38d53d27058e75", "license": "BSD-3-Clause, Apache-2.0, dependency licenses", "url": "https://files.pythonhosted.org/packages/20/28/d021e6719da9ebceb75703cf14f7a497aca52e6540061cee6c3194108fd5/pypdfium2-5.16.0-py3-none-manylinux_2_17_x86_64.manylinux2014_x86_64.whl"},
  "pyppmd": {"version": "1.3.3", "size": 149560, "sha256": "1a1aeacae8796229b53dea13c429c5a51d749f9161613d1592fff93b6b305afb", "license": "LGPL-2.1-or-later", "url": "https://files.pythonhosted.org/packages/ef/a4/8462836e2e8004461e74550a94fbb4e1a417251c7f13c5058404457413f1/pyppmd-1.3.3-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.manylinux_2_28_x86_64.whl"},
  "python-dateutil": {"version": "4.0.0", "size": 92853, "sha256": "a5e246f79eb80475e691bf93862cead98decd8a498cf53ba0516fcdc0f50dc1c", "license": "BSD-3-Clause", "url": "https://files.pythonhosted.org/packages/2f/a9/52b89563d154433d79b51ed1eb4842bf7334cb2696891a7fe135618853d7/python_dateutil-4.0.0-py3-none-any.whl"},
  "python-docx": {"version": "1.2.0", "size": 252987, "sha256": "3fd478f3250fbbbfd3b94fe1e985955737c145627498896a8a6bf81f4baf66c7", "license": "MIT License", "url": "https://files.pythonhosted.org/packages/d0/00/1e03a4989fa5795da308cd774f05b704ace555a70f9bf9d3be057b680bcf/python_docx-1.2.0-py3-none-any.whl"},
  "python-pptx": {"version": "1.0.2", "size": 472788, "sha256": "160838e0b8565a8b1f67947675886e9fea18aa5e795db7ae531606d68e785cba", "license": "MIT License", "url": "https://files.pythonhosted.org/packages/d9/4f/00be2196329ebbff56ce564aa94efb0fbc828d00de250b1980de1a34ab49/python_pptx-1.0.2-py3-none-any.whl"},
  "reportlab": {"version": "5.2.0", "size": 2018195, "sha256": "f4a845887546f3df3fe67b5efc48742daa3bf5540a756921e1e3253f0cd70629", "license": "BSD License", "url": "https://files.pythonhosted.org/packages/41/aa/4816e6962bf88ec5c73185a5bd2b5185cfe76c1768c26ab2977e46950064/reportlab-5.2.0-py3-none-any.whl"},
  "six": {"version": "1.17.0", "size": 11050, "sha256": "4721f391ed90541fddacab5acf947aa0d3dc7d27b2e1e8eda2be8970586c3274", "license": "MIT License", "url": "https://files.pythonhosted.org/packages/b7/ce/149a00dd41f10bc29e5921b496af8b574d8413afcd5e30dfa0ed46c2cc5e/six-1.17.0-py2.py3-none-any.whl"},
  "texttable": {"version": "1.7.6", "size": 11013, "sha256": "34ffb8aa73dc6b1f4a2fc277b3352a82c5f73b7e37e1e3b88d484c01afbd52ea", "license": "MIT", "url": "https://files.pythonhosted.org/packages/01/86/8a26635d59920cdfe52c55fe1c5920d6199a06fa5c54e0aaecc827f7b28f/texttable-1.7.6-py2.py3-none-any.whl"},
  "typing-extensions": {"version": "4.16.0", "size": 45571, "sha256": "481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8", "license": "PSF-2.0", "url": "https://files.pythonhosted.org/packages/49/d3/b8441a820a491ddfc024b0b0cf0393375b75ea13866d9c66727e54c2fc80/typing_extensions-4.16.0-py3-none-any.whl"},
  "XlsxWriter": {"version": "3.3.7", "size": 194569, "sha256": "84de3a3305e003b4d5a8dfaa48af9b62dc0f3c8a216bda967d032e9e6ec738ae", "license": "BSD-2-Clause", "url": "https://files.pythonhosted.org/packages/ec/ae/fff452ce6310e87e8b94ea9b941123320b0b1567367466afab7c9ef8d60c/xlsxwriter-3.3.7-py3-none-any.whl"},
  "ziglang": {"version": "0.17.1", "size": 101083562, "sha256": "ea6cc5d87b033cf0aedfbc8f9549a908cae6c50ac31f1698188fa48a74524b54", "license": "MIT", "url": "https://files.pythonhosted.org/packages/59/e3/2a34676370a11c36b7cd04ffb2439c1089c0530cf4b01408c77cf7f8d9c3/ziglang-0.17.1-py3-none-manylinux_2_12_x86_64.manylinux2010_x86_64.musllinux_1_1_x86_64.whl"}}}""")
SOURCE = "https://files.pythonhosted.org/"
UBUNTU = "https://archive.ubuntu.com/ubuntu/pool/"
INDEX = "https://pypi.org/simple"
SPARE = 700_000_000  # bytes that stay free for the desktop
SPEC = re.compile(r"[A-Za-z0-9][\w.-]{0,80}(\[[\w,-]{1,60}\])?((===?|>=|<=|~=|!=|<|>)[\w.*+!-]{1,40}(,(==|>=|<=|~=|!=|<|>)[\w.*+!-]{1,40}){0,3})?")


class Problem(Exception):
    """A reason for people, with a way to go on."""


def setting():
    return Path.home()/".config/claudevm/tools-folder"


def _free(folder):
    while not folder.exists():
        folder = folder.parent
    return shutil.disk_usage(folder).free


def place():
    """The folder the owner chose, or the usual one. If the usual disk is nearly full, another own disk with more room."""
    try:
        chosen = Path(setting().read_text("utf8").strip())
        if chosen.is_absolute() and (chosen.is_dir() or chosen.parent.is_dir()):
            return chosen
    except (OSError, ValueError):
        pass
    usual = Path.home()/".local/share/claudevm-tools"
    if usual.exists() or _free(usual) > 2*SPARE:
        return usual
    others = [Path(line.split()[1].replace("\\040", " ")) for line in open("/proc/mounts") if line.split()[2] in ("ext4", "xfs", "btrfs")]
    others = [p for p in others if os.access(p, os.W_OK) and p != Path("/") and _free(p) > max(4*SPARE, _free(usual))]
    return max(others, key=_free)/"claudevm-tools" if others else usual


def _folder(*parts):
    path = place().joinpath(*parts)
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


@contextlib.contextmanager
def _alone(name, wait=True):
    """One process at a time. Yields False when somebody else has it and wait is off."""
    with open(_folder("locks")/(re.sub(r"\W", "-", name)+".lock"), "a") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            yield False
            return
        yield True


def _write(path, data):
    draft = path.with_name(f".{path.name}-{secrets.token_hex(4)}")
    draft.write_bytes(data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode())
    os.replace(draft, path)


# ---------- packages ----------
def _pack(name):
    row = LIST["packages"][name]
    return place()/"packs"/f"{name}-{row['version']}-{row['sha256'][:10]}"


def _inside(name):
    """Where a file of a wheel goes, as parts. None means it is not needed."""
    parts = name.split("/")
    if not parts[0].endswith(".data"):
        return parts
    if len(parts) < 3 or parts[1] == "headers":
        return None
    return parts[2:] if parts[1] in ("purelib", "platlib") else [".data", *parts[1:]]


def _records(folder):
    for path in folder.glob("*.dist-info/RECORD"):
        for row in csv.reader(io.StringIO(path.read_text("utf8"))):
            if len(row) >= 3 and row[1].startswith("sha256=") and not row[0].startswith(("..", "/")) and (parts := _inside(row[0])):
                yield "/".join(parts), row[1][7:], int(row[2] or 0)


def _whole(folder, deep=False):
    """Whether all files are there. deep reads every byte, otherwise the sizes have to match."""
    try:
        if json.loads((folder/"ready.json").read_bytes()).get("format") != 1:
            return False
        for name, digest, size in _records(folder):
            path = folder/name
            if path.stat().st_size != size:
                return False
            if deep and base64.urlsafe_b64encode(hashlib.sha256(path.read_bytes()).digest()).rstrip(b"=").decode() != digest:
                return False
        return True
    except (OSError, ValueError, KeyError):
        return False


def _fetch(row, say):
    """Resumes after an interruption. The checksum decides, not the connection."""
    part, tries = _folder("downloads")/(row["sha256"]+".part"), 0
    while True:
        have = part.stat().st_size if part.exists() else 0
        if have >= row["size"]:
            with part.open("rb") as file:
                good = have == row["size"] and hashlib.file_digest(file, "sha256").hexdigest() == row["sha256"]
            if good:
                return part
            part.unlink()
            have, tries = 0, tries+1
            if tries > 2:
                raise Problem("下载到的文件和清单里的校验值不一致，没有使用。可能是网络中间改动了内容，请稍后再试。")
        try:
            ask = urllib.request.Request(row["url"], headers={"User-Agent": "claudevm-tools", **({"Range": f"bytes={have}-"} if have else {})})
            with urllib.request.urlopen(ask, timeout=30) as answer:
                if not answer.url.startswith(UBUNTU if row["url"].startswith(UBUNTU) else SOURCE):
                    raise Problem("下载被转到了别的网站，已停止。")
                if have and answer.status != 206:
                    have = 0
                with part.open("ab" if have else "wb") as out:
                    while block := answer.read1(1 << 17):
                        out.write(block)
                        have += len(block)
                        say(len(block))
                        if have > row["size"]:
                            raise Problem("下载的文件比清单里的大，已停止。")
            if have < row["size"]:
                raise OSError("the connection ended early")
        except OSError as error:
            number = getattr(error, "code", 0)
            if number == 416:
                part.unlink(missing_ok=True)
            elif isinstance(number, int) and 400 <= number < 500 and number not in (408, 429):
                raise Problem(f"下载来源拒绝了请求（{number}）。原有工具没有变化。") from error
            tries += 1
            if tries > 5:
                raise Problem("下载多次中断，已经下好的部分会保留。请检查工作机的网络，稍后再试一次，会接着下载。") from error
            time.sleep(min(2**tries, 15))


def _unpack(file, target):
    """A wheel is an archive. Its files are put in place, nothing in it is started."""
    with zipfile.ZipFile(file) as archive:
        items, total = archive.infolist(), 0
        for item in items:
            total += item.file_size
            parts = item.filename.split("/")
            if item.filename.startswith("/") or ".." in parts or "\\" in item.filename or (item.external_attr >> 16) & 0o170000 == 0o120000 or total > 3_000_000_000:
                raise Problem("工具文件的内容不正常，没有使用。")
            parts = _inside(item.filename)
            if not parts:
                continue
            path = target.joinpath(*parts)
            if item.is_dir():
                path.mkdir(parents=True, exist_ok=True)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as source, path.open("wb") as out:
                shutil.copyfileobj(source, out, 1 << 20)
            path.chmod(0o755 if (item.external_attr >> 16) & 0o111 else 0o644)


def _unpack_deb(file, target):
    """A package of Ubuntu, unpacked into a folder of its own. Its installation scripts are not used."""
    done = subprocess.run(["/usr/bin/dpkg-deb", "-x", str(file), str(target)], capture_output=True, timeout=300)
    if done.returncode:
        raise Problem("工具文件解不开，没有使用。")
    rows, root = [], target.resolve()
    for path in sorted(target.rglob("*")):
        if path.is_symlink():
            if not path.resolve().is_relative_to(root):
                path.unlink()  # leads to a part of the system that is not used here
        elif path.is_file():
            data = path.read_bytes()
            path.chmod(0o755 if path.stat().st_mode & 0o111 else 0o644)
            rows.append(f'"{path.relative_to(target).as_posix()}",sha256={base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()},{len(data)}\n')
        elif path.is_dir():
            path.chmod(0o755)
    (target/"ubuntu.dist-info").mkdir()
    (target/"ubuntu.dist-info/RECORD").write_text("".join(rows), "utf8")


def _one(name, say):
    """Prepares one package. Several sessions may ask at once, only the first one downloads."""
    row, folder = LIST["packages"][name], _pack(name)
    with _alone(folder.name):
        if _whole(folder):
            say(row["size"])
            return False
        file = _fetch(row, say)
        draft = _folder("packs")/(".new-"+secrets.token_hex(6))
        try:
            draft.mkdir()
            (_unpack_deb if row["url"].endswith(".deb") else _unpack)(file, draft)
            _write(draft/"ready.json", dict(format=1, name=name, version=row["version"], sha256=row["sha256"], bytes=sum(p.stat().st_size for p in draft.rglob("*") if p.is_file())))
            if not _whole(draft, deep=True):
                raise Problem("工具文件解开后核对不一致，没有使用。")
            if folder.exists():  # damaged
                os.rename(folder, folder.with_name(".old-"+secrets.token_hex(6)))
            os.rename(draft, folder)
        finally:
            shutil.rmtree(draft, ignore_errors=True)
        file.unlink(missing_ok=True)
        return True


# ---------- environments ----------
COMMANDS = {"ffmpeg": ("imageio-ffmpeg", "imageio_ffmpeg/binaries/ffmpeg-*"), "pandoc": ("pypandoc-binary", "pypandoc/files/pandoc"), "node": ("nodejs-wheel-binaries", "nodejs_wheel/bin/node"),
            "cmake": ("cmake", "cmake/data/bin/cmake"), "ctest": ("cmake", "cmake/data/bin/ctest"), "ninja": ("ninja", ".data/scripts/ninja"), "make": ("make", "usr/bin/make"),
            "zig": ("ziglang", "ziglang/zig"), "git": ("git", "usr/bin/git")}
# Usual names for the compiler. One that belongs to the system itself comes first.
COMPILERS = {"cc": "cc -fno-sanitize=undefined", "gcc": "cc -fno-sanitize=undefined", "clang": "cc -fno-sanitize=undefined", "c++": "c++ -fno-sanitize=undefined",
             "g++": "c++ -fno-sanitize=undefined", "clang++": "c++ -fno-sanitize=undefined", "ar": "ar", "ranlib": "ranlib"}
NPM = {"npm": "npm-cli.js", "npx": "npx-cli.js"}


def _script(path, text):
    path.write_text("#!/bin/sh\n"+text+"\n", "utf8")
    path.chmod(0o755)


def _environment(target, folders):
    """An ordinary Python environment that only points to the shared folders."""
    if (target/"pyvenv.cfg").is_file():
        return target
    draft = _folder("envs")/(".new-"+secrets.token_hex(6))
    site = draft/f"lib/python{sys.version_info[0]}.{sys.version_info[1]}/site-packages"
    site.mkdir(parents=True)
    (draft/"bin").mkdir()
    (site/"claudevm.pth").write_text("".join(f"{p}\n" for p in folders), "utf8")
    for name in ("python", "python3"):
        (draft/"bin"/name).symlink_to("/usr/bin/python3")
    for name, (package, pattern) in COMMANDS.items():
        for found in _pack(package).glob(pattern) if package in LIST["packages"] and _pack(package) in folders else ():
            if name == "git":
                inside = found.parent.parent
                _script(draft/"bin"/name, f'[ -x /usr/bin/git ] && exec /usr/bin/git "$@"\nGIT_EXEC_PATH="{inside}/lib/git-core" GIT_TEMPLATE_DIR="{inside}/share/git-core/templates" exec "{found}" "$@"')
                continue
            (draft/"bin"/name).symlink_to(found)
            if name == "zig":
                for tool, words in COMPILERS.items():
                    _script(draft/"bin"/tool, f'[ -x "/usr/bin/{tool}" ] && exec "/usr/bin/{tool}" "$@"\nexec "{found}" {words} "$@"')
            if name == "node":
                for tool, script in NPM.items():
                    # Scripts of downloaded packages do not run by themselves. npm install --ignore-scripts=false says otherwise.
                    _script(draft/"bin"/tool, f'here=$(dirname "$0")\nPATH="$here:$PATH" npm_config_ignore_scripts="${{npm_config_ignore_scripts:-true}}" npm_config_update_notifier=false npm_config_prefix="${{npm_config_prefix:-{place()}/npm}}" exec "$here/node" "{found.parent.parent}/lib/node_modules/npm/bin/{script}" "$@"')
    (draft/"pyvenv.cfg").write_text("home = /usr/bin\ninclude-system-site-packages = true\n", "utf8")
    try:
        os.rename(draft, target)
    except OSError:  # another session was faster
        shutil.rmtree(draft, ignore_errors=True)
    return target


def _ready():
    return [key for key, item in LIST["sets"].items() if all(_whole(_pack(n)) for n in item["packages"])]


def _join():
    """Makes everything that is complete available under one address that does not change."""
    with _alone("current"):
        folders = sorted({_pack(n) for key in _ready() for n in LIST["sets"][key]["packages"]})
        if not folders:
            (place()/"current").unlink(missing_ok=True)
            return None
        name = hashlib.sha256("\n".join(["2", *map(str, folders)]).encode()).hexdigest()[:16]
        _environment(place()/"envs"/name, folders)
        link = place()/"current"
        if not link.is_symlink() or os.readlink(link) != "envs/"+name:
            draft = place()/(".link-"+secrets.token_hex(4))
            draft.symlink_to("envs/"+name)
            os.replace(draft, link)
        return link


def _own(wanted):
    return place()/"own"/hashlib.sha256("\n".join(sorted(wanted)).encode()).hexdigest()[:16]


def _own_packages(wanted, say):
    """Exact packages for one project, next to the shared ones. Ready-made packages only, so nothing is built or run."""
    target = _own(wanted)
    with _alone("own-"+target.name):
        if (target/"ready.json").is_file() and all((target/"site"/name).is_file() for name, *_ in _records(target/"site")):
            return target
        _one("pip", say)
        draft = _folder("own")/(".new-"+secrets.token_hex(6))
        try:
            done = subprocess.run([sys.executable, "-B", "-c", "import sys;sys.path.insert(0,sys.argv.pop(1));from pip._internal.cli.main import main;sys.exit(main())", str(_pack("pip")),
                "--isolated", "--no-input", "--disable-pip-version-check", "--retries", "5", "--timeout", "30", "install", "--no-cache-dir", "--only-binary", ":all:", "--index-url", INDEX, "--no-compile", "--target", str(draft/"site"), *sorted(wanted)],
                capture_output=True, text=True, timeout=1500, env={"PATH": "/usr/bin:/bin", "HOME": str(Path.home()), "LANG": "C.UTF-8", "TMPDIR": str(_folder("downloads"))}, cwd=_folder("downloads"))
            if done.returncode:
                lines = [x for x in done.stderr.splitlines() if x.startswith("ERROR")]
                raise Problem("没有准备好这些包："+(lines[-1][7:300] if lines else "网络中断或名称不对")+"。请核对名称和版本。")
            _environment_own(draft, target)
            _write(draft/"ready.json", dict(format=1, packages=sorted(wanted), created=round(time.time())))
            if target.exists():
                os.rename(target, target.with_name(".old-"+secrets.token_hex(6)))
            os.rename(draft, target)
        finally:
            shutil.rmtree(draft, ignore_errors=True)
        return target


def _environment_own(draft, target):
    site = draft/f"lib/python{sys.version_info[0]}.{sys.version_info[1]}/site-packages"
    site.mkdir(parents=True)
    (draft/"bin").mkdir()
    (site/"claudevm.pth").write_text(f"{target}/site\n", "utf8")
    for name in ("python", "python3"):
        (draft/"bin"/name).symlink_to("/usr/bin/python3")
    (draft/"pyvenv.cfg").write_text("home = /usr/bin\ninclude-system-site-packages = false\n", "utf8")


# ---------- what sessions call ----------
def _key(sets, packages):
    return hashlib.sha256(json.dumps([sorted(set(sets)), sorted(set(packages))]).encode()).hexdigest()[:16]


def work(sets, packages):
    """Runs in a process of its own, so it goes on when the session that asked is closed."""
    key = _key(sets, packages)
    note = _folder("jobs")/(key+".json")
    began = time.time()
    with _alone("job-"+key):
        # Two sessions may both have started a worker. The later one finds the work done, or the reason why it was not.
        if _where(sets, packages):
            return _write(note, dict(state="ready"))
        with contextlib.suppress(OSError, ValueError):
            if note.stat().st_mtime > began and json.loads(note.read_bytes())["state"] == "failed":
                return
        names = sorted({n for s in sets for n in LIST["sets"][s]["packages"]}, key=lambda n: LIST["packages"][n]["size"])
        total, done, last = sum(LIST["packages"][n]["size"] for n in names), 0, 0

        turn = threading.Lock()

        def say(count):
            nonlocal done, last
            with turn:
                done += count
                if time.monotonic()-last < .5:
                    return
                last = time.monotonic()
                _write(note, dict(state="preparing", sets=sets, packages=packages, percent=min(99, round(100*done/max(total, 1))), megabytes=round(total/1e6)))
        try:
            say(0)
            if total*4+SPARE > _free(place()):
                raise Problem(f"磁盘空间不够：需要约 {total*4//10**6} MB，并给桌面留出 {SPARE//10**6} MB。请清理空间，或请机主换一个位置。")
            with ThreadPoolExecutor(4) as pool:  # each connection waits longer than it loads, most packages are small
                try:
                    for ready in [pool.submit(_one, name, say) for name in names]:
                        ready.result()
                except BaseException:
                    pool.shutdown(cancel_futures=True)
                    raise
            if sets:
                _join()
            if "build" in sets:
                _warm()
            if packages:
                _own_packages(packages, say)
            _write(note, dict(state="ready"))
        except Problem as problem:
            _write(note, dict(state="failed", sets=sets, packages=packages, error=str(problem)))
        except Exception as error:
            _write(note, dict(state="failed", sets=sets, packages=packages, error=f"准备工具时出错（{type(error).__name__}），原有工具没有变化。可以再试一次。"))
        for old in (*place().glob("*/.new-*"), *place().glob("*/.old-*")):
            if time.time()-old.stat().st_mtime > 86400:
                shutil.rmtree(old, ignore_errors=True)


def warm():
    """What the compiler makes once for every machine. Projects start with a copy of it, otherwise each would wait for a minute."""
    return place()/"compiled"/LIST["packages"]["ziglang"]["version"]


def _warm():
    if warm().is_dir():
        return
    draft = _folder("compiled")/(".new-"+secrets.token_hex(6))
    draft.mkdir()
    env = dict(PATH=f"{place()}/current/bin:/usr/bin:/bin", HOME=str(draft), ZIG_GLOBAL_CACHE_DIR=str(draft/"cache"), ZIG_LOCAL_CACHE_DIR=str(draft/"cache"))
    for name, text in (("a.c", "#include <stdio.h>\nint main(void){puts(\"1\");return 0;}\n"), ("b.cpp", "#include <iostream>\n#include <vector>\nint main(){std::vector<int> v{1};std::cout<<v.size();}\n")):
        (draft/name).write_text(text)
        done = subprocess.run([str(place()/"current/bin"/("c++" if name == "b.cpp" else "cc")), name, "-o", "try"], cwd=draft, env=env, capture_output=True, timeout=900)
        if done.returncode or subprocess.run([str(draft/"try")], capture_output=True, timeout=20).stdout.strip() != b"1":
            shutil.rmtree(draft, ignore_errors=True)
            raise Problem("编译器装好了，但试编译没有通过。请运行 repair 后再试。")
    with contextlib.suppress(OSError):
        os.rename(draft/"cache", warm())
    shutil.rmtree(draft, ignore_errors=True)


def _sound(link):
    """False when the folder with the tools was moved: its links still lead to the old place. They are made again then, without a download."""
    try:
        return all(Path(line).is_dir() for file in link.glob("lib/python3*/site-packages/claudevm.pth") for line in file.read_text("utf8").splitlines())
    except (OSError, ValueError):
        return False


def _where(sets, packages):
    if packages:
        python = _own(packages)/"bin/python"
        return dict(python=str(python)) if (_own(packages)/"ready.json").is_file() else None
    link = place()/"current"
    if set(sets) <= set(_ready()) and link.exists() and _sound(link):
        found = [n for n in (*COMMANDS, *NPM, *COMPILERS) if (link/"bin"/n).exists()]
        return dict(python=str(link/"bin/python"), commands={n: str(link/"bin"/n) for n in found})
    return None


def _apart(*args):
    subprocess.Popen([sys.executable, "-I", "-B", str(Path(__file__).resolve()), *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)


def prepare(sets=(), packages=(), wait=40):
    """Returns the paths to use, or how far it is. Asking again never starts a second download."""
    sets, packages = list(dict.fromkeys(sets)), list(dict.fromkeys(packages))
    if not sets and not packages or len(sets)+len(packages) > 30:
        raise Problem("请说明需要哪组工具，或哪些 Python 包。")
    for name in sets:
        if name not in LIST["sets"]:
            raise Problem("没有名为「"+str(name)[:40]+"」的工具组。可用："+"、".join(LIST["sets"])+"。其他 Python 包请用 packages 指定。")
    for name in packages:
        if not isinstance(name, str) or not SPEC.fullmatch(name):
            raise Problem("包的写法不对。只能写名称和版本，例如 pandas==2.2.3，不能写网址或文件。")
    if sys.version_info[:2] != (3, 12) or os.uname().machine != "x86_64":
        raise Problem("工具清单是为 Ubuntu 24.04（Python 3.12，64 位）准备的，这台工作机不同。")
    if found := _where(sets, packages):
        return dict(state="ready", **found)
    key = _key(sets, packages)
    note = _folder("jobs")/(key+".json")
    with _alone("job-"+key, wait=False) as free:
        if free:
            note.unlink(missing_ok=True)
    if free:
        _apart("--work", json.dumps([sets, packages]))
    stop = time.monotonic()+wait
    while True:
        try:
            now = json.loads(note.read_bytes())
        except (OSError, ValueError):
            now = dict(state="preparing", percent=0)
        if now["state"] == "failed":
            raise Problem(now["error"])
        if now["state"] == "ready" and (found := _where(sets, packages)):
            return dict(state="ready", **found)
        if time.monotonic() > stop:
            return dict(now, state="preparing", hint="还在准备，不会因为会话关闭而中断。过一会儿用同样的参数再查询，不会重复下载。")
        time.sleep(.2)


def status():
    """What is there, for Claude and for the page on Windows."""
    ready, rows = set(_ready()), []
    for key, item in LIST["sets"].items():
        packs = [_pack(n) for n in item["packages"]]
        kept = [p for p in packs if (p/"ready.json").is_file()]
        damaged = [p for p in kept if not _whole(p)]
        rows.append(dict(name=key, title=item["title"], state="ready" if key in ready else "damaged" if damaged else "missing", download_mb=round(sum(LIST["packages"][n]["size"] for n in item["packages"])/1e6),
                         versions={n: LIST["packages"][n]["version"] for n in item["show"]}))
    used = older = 0
    for path in place().glob("packs/[!.]*/ready.json"):
        with contextlib.suppress(OSError, ValueError):
            size = json.loads(path.read_bytes()).get("bytes", 0)
            used += size
            older += size if path.parent not in map(_pack, LIST["packages"]) else 0
    busy, failed = [], []
    for path in place().glob("jobs/*.json"):
        with contextlib.suppress(OSError, ValueError):
            now = json.loads(path.read_bytes())
            if now["state"] == "failed" and time.time()-path.stat().st_mtime < 86400:
                failed.append({k: now.get(k) for k in ("sets", "packages", "error")})
            elif now["state"] == "preparing":
                with _alone("job-"+path.stem, wait=False) as over:
                    if not over:
                        busy.append({k: now.get(k) for k in ("sets", "packages", "percent")})
    own = [json.loads(p.read_bytes())["packages"] for p in sorted(place().glob("own/*/ready.json"))]
    return dict(folder=str(place()), used_mb=round(used/1e6), older_mb=round(older/1e6), busy=busy, failed=failed, free_mb=round(_free(place())/1e6), sets=rows, own=own[:40], **(_where([], []) or {}))


def repair(deep=True):
    """Looks at every file and fetches again what is damaged. Returns the sets that were touched."""
    note = _folder("jobs")/"repair.json"
    with _alone("job-repair", wait=False) as mine:
        if not mine:
            return []
        _write(note, dict(state="preparing", sets=["repair"], percent=0))
        try:
            return _repair(deep)
        finally:
            note.unlink(missing_ok=True)


def _repair(deep):
    bad = [n for n in LIST["packages"] if (_pack(n)/"ready.json").is_file() and not _whole(_pack(n), deep)]
    for name in bad:
        with _alone(_pack(name).name):
            if _pack(name).exists():
                os.rename(_pack(name), _pack(name).with_name(".old-"+secrets.token_hex(6)))
    for draft in place().glob("envs/*"):  # small folders of links, made again from the packages
        with contextlib.suppress(OSError):
            os.rename(draft, draft.with_name(".old-"+secrets.token_hex(6)))
    sets = [key for key, item in LIST["sets"].items() if set(bad) & set(item["packages"])]
    _join()
    for old in (*place().glob("packs/.old-*"), *place().glob("envs/.old-*")):
        shutil.rmtree(old, ignore_errors=True)
    if sets:
        prepare(sets)
    return sets


def remove(name):
    """Takes one set away. What another set needs stays."""
    if name not in LIST["sets"]:
        raise Problem("没有这组工具。")
    keep = {n for key in _ready() if key != name for n in LIST["sets"][key]["packages"]}
    gone = []
    for package in set(LIST["sets"][name]["packages"])-keep:
        with _alone(_pack(package).name):
            if _pack(package).exists():
                gone.append(_pack(package).with_name(".old-"+secrets.token_hex(6)))
                os.rename(_pack(package), gone[-1])
    _join()
    for folder in gone:
        shutil.rmtree(folder, ignore_errors=True)


def tidy():
    """Takes away packages of earlier lists. The current address does not lead to them any more."""
    current = set(map(_pack, LIST["packages"]))
    for folder in place().glob("packs/[!.]*"):
        if folder not in current:
            shutil.rmtree(folder, ignore_errors=True)


def owner(ask):
    """What the page on Windows may ask for."""
    action, error = ask.get("action"), None
    try:
        if action == "prepare":
            prepare([ask.get("name")], wait=0)
        elif action == "repair":
            _apart("--repair")
            time.sleep(.3)
        elif action == "remove":
            remove(ask.get("name"))
        elif action == "tidy":
            tidy()
        elif action != "status":
            raise Problem("工作机里的助手不认识这个操作。")
    except Problem as problem:
        error = str(problem)
    return dict(status(), **({"error": error} if error else {}))


def describe():
    """One paragraph for the tool list, so every new session knows without asking."""
    ready = _ready()
    text = "Ready now: "+(", ".join(ready) if ready else "nothing yet")+"."
    if ready and (place()/"current").exists():
        text += f" Run Python programs with {place()}/current/bin/python (it finds all prepared packages); other commands are in the same folder."
    left = [f"{key} ({item['use']})" for key, item in LIST["sets"].items() if key not in ready]
    return text+(" Can be prepared: "+"; ".join(left)+"." if left else "")


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:2] == ["--work"]:
        work(*json.loads(sys.argv[2]))
    elif sys.argv[1:] == ["--status"]:
        print(json.dumps(status(), ensure_ascii=False, indent=1))
    elif sys.argv[1:] == ["--repair"]:
        print("修复："+("、".join(repair()) or "没有发现损坏"))
