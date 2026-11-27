# xapian-scws2

为 Xapian 2.x 添加 scws2 中文分词支持，并维护随上游发布版更新的源码补丁、构建脚本和整合测试。

发行包为 `xapian-scws2-X.Y.Z.tar.gz`，版本与 `xapian-core` 一致，库名、头文件和数据库 API 沿用 Xapian。当前补丁基线为 2.1.0；其他版本需通过打补丁、构建和测试确认兼容。

## 补丁内容

### 中文分词与位置

- 编译启用 scws2 后，`TermGenerator` 和 `QueryParser` 自动对连续 Han 字符使用 `SCWS2_SEARCH`，按需加载默认词典，无需显式调用 load/set API。英文、数字和查询语法仍由 Xapian 处理。
- 主词携带连续位置；完全包含于单个主词的补词共享该主词位置，交叉补词不带位置。主词被停用或超长过滤时，其补词不借用相邻位置。
- 中文主词和补词跳过英文 stemming，不额外生成 `Z` 词项，包括 `STEM_ALL`；英文词干行为保持不变。
- 普通查询按默认 AND/OR 组合主词，接受完整覆盖中文段的替代切分，其余补词通过 `OP_AND_MAYBE` 参与评分。替代切分枚举有数量与深度限制。
- 包含补词可参与短语、NEAR、ADJ；交叉补词只能参与不要求位置的匹配。例如“南京市长江大桥”可被 `南京大桥` 和 `"南京大桥"` 命中，“市长”不支持位置查询。
- 显式 `FLAG_NGRAMS`、`FLAG_WORD_BREAKS` 或 `XAPIAN_CJK_NGRAM` 覆盖默认分词路径；ICU 路径要求构建时提供 ICU。
- `MSet::snippet()` 使用默认词典支持中文主词及补词高亮；不继承 `QueryParser` 的自定义词典上下文。

词典或分词、位置策略变化后应重建索引。

### 分词上下文 API

`QueryParser` 和 `TermGenerator` 均提供：

```cpp
void load_scws2(const char* path = nullptr, bool memory = false);
void set_scws2(void* handle);
void* get_scws2();
```

`load_scws2()` 加载 XDB2 词典，空路径使用默认词典，失败保留原上下文。`set_scws2()` 接管 `scws2_t` 的所有权，同指针重复设置安全，空指针恢复惰性初始化。`get_scws2()` 返回借用指针，可通过 scws2 API 配置，调用方不得释放。

同一句柄不得交给两个独立所有者。复制 Xapian 对象会共享内部状态和分词上下文，并发使用时应创建独立对象。

### 同义词与补词权重

`QueryParser` 新增：

```cpp
void set_syn_scale(double scale);       // 数据库同义词倍率，默认 1
void set_scws2_scale(double scale);      // 分词替代路径和可选补词倍率，默认 1
void set_synonym_flags(unsigned flags);  // 同义词解释策略，默认 0
```

倍率必须是有限非负数；无效值抛出 `InvalidArgumentError` 并保留原值。0 保留召回但不计分，1 不降权，大于 1 可增强。两种倍率独立设置；数据库同义词仍需通过 Xapian 原有 AUTO/显式同义词标志启用：

```cpp
qp.set_syn_scale(0.3);
qp.set_scws2_scale(0.5);
auto query = qp.parse_query(text, Xapian::QueryParser::FLAG_DEFAULT |
                                 Xapian::QueryParser::FLAG_AUTO_MULTIWORD_SYNONYMS);
```

两种倍率均为 1 时沿用原生 `OP_SYNONYM` 机制；加权时使用 `MAX(original, scale * expanded)` 独立计分并取最高分，避免原词与扩展分支直接叠加。它使同义词相对降权，实际排序仍受词频、文档长度等因素影响；其统计口径不同于原生虚拟词，不能视为对原生最终总分直接乘倍率。调用方再包入原生 `OP_SYNONYM` 会丢失内层缩放效果。

`set_synonym_flags()` 可按位组合以下策略；设置时覆盖全部标志，未知位报错。仅调整倍率无需设置这些标志：

| 标志 | 行为 |
| --- | --- |
| `SYNONYM_GLOBAL` | 当前字段的原词、词干记录均未命中时，回退全局记录，并给全局目标添加当前字段前缀。字段专属记录优先。 |
| `SYNONYM_MULTIWORD` | 将目标按 ASCII 空格/Tab 拆成字面词项，以默认操作符组合。例如 AND 下 `nyc → new york` 要求两个目标词；不解释为查询语法或自动短语。 |

默认标志为 0，保留原生字段查找与不透明目标词项处理。全局词干目标 `Zfind` 加上字段前缀 B 后为 `ZBfind`；字段专属目标应存储完整词项编码。

展开支持多词源、多个字段前缀及显式 `~中文`。启用扩展标志后，连续中文段可用空格连接主词作为完整源键，如 `中文 分词` 对应 `中文分词`。普通引号短语不自动展开；显式短语可用 `~"hello world"`。复杂展开用于位置运算仍受 Xapian 的限制。

这些查询扩展无需重建索引，通用同义词 API 在关闭 scws2 时也可使用。

### 解析器复用与词项枚举

`QueryParser::clear()` 清除字段前缀、范围处理器、停用词记录、unstem 映射、错误及纠错结果，并将同义词标志和两种倍率恢复默认值；保留数据库、stemmer、stopper、默认操作符、展开限制及分词上下文。复制的解析器共享状态，也会观察到重置。

`Query::get_main_terms_begin/end()` 递归忽略 `AND_NOT` 的右支和 `AND_MAYBE` 的额外加权支，适用于展示词、高亮词及日志，保留词项位置顺序和去重规则。原生 `get_terms_begin/end()` 仍完整枚举；文档实际匹配的词使用 `Enquire::get_matching_terms_begin()`。

## 编译安装

先按 [scws2 项目说明](https://github.com/hightman/scws2) 安装核心库和 XDB2 词典。本补丁默认查找 `/usr/local/scws2`，默认词典为核心 prefix 下的 `etc/dict.xdb`；本项目不附带核心库或词典。

源码发行包包含生成后的构建文件和解析器，普通编译无需 Autotools 或 Lemon，需要 C++17 编译器、Make 和 Xapian 的常规依赖：

```sh
tar -xzf xapian-scws2-2.1.0.tar.gz
cd xapian-scws2-2.1.0
./configure --prefix=/usr/local/xapian2 --with-scws2=/usr/local/scws2 --disable-documentation
make -j4
make check
make install
```

| configure 选项 | 作用 |
| --- | --- |
| `--with-scws2=PREFIX` | 优先读取 prefix 下的 `scws2.pc`，否则探测其头文件和库，并验证所需 API。 |
| `--with-scws2` | 通过 pkg-config 查找，必要时回退 `/usr/local/scws2`。 |
| `--with-scws2-dict=/absolute/path/dict.xdb` | 覆盖默认词典路径；默认值跟随 scws2 prefix，首次中文调用时加载。 |
| `--without-scws2` | 保留上游分词路径，分词上下文 API 抛出 `FeatureUnavailableError`；不传启用选项时也关闭。 |

## 制作与维护补丁

维护环境需要 Python 3.12+、patch、C/C++ 编译器、Make、Perl、Autoconf、Automake 和 Libtool。Lemon 使用 Xapian 源码自带版本。

```sh
python3 scripts/release.py                 # 获取官方最新稳定发布版
python3 scripts/release.py 2.1.0           # 指定版本，最低 2.0.0
python3 scripts/release.py 2.1.0 --force    # 更新补丁后重新制作同版本
python3 scripts/release.py --publish       # 制作或复用最新稳定版并发布到 GitHub
```

可用 `-j N` 设置构建并行度，`--scws2-prefix` 指定已安装核心库，`--scws2-source` 指定 scws2 源码目录；测试需要其中的 `tools/scws2-dict.c` 编译临时小词典。

`--publish` 需要已登录的 GitHub CLI（`gh auth login`）、指向 GitHub 仓库的 `origin` 和干净的 Git 工作区。可指定版本，例如 `python3 scripts/release.py 2.1.0 --publish`；本地产物缺失或校验不通过时先构建，构建或测试失败立即中断，保留日志，不创建 tag 或 Release。`--force --publish` 强制重建后发布。

发布时为当前提交创建并推送 `vX.Y.Z` tag，上传源码包、SHA256 文件及存在时的验证记录，附件全部上传成功后才公开 Release。本地或远程已有同名 tag 时直接中断，不覆盖；发布中断后保留已创建的 tag 和草稿 Release，供维护者检查处理后再重试。

入口先核对 `dist` 中同版本产物的 SHA256 和包内版本，有效则复用；否则下载上游源码、应用零 fuzz 补丁、重新生成构建文件和解析器，再编译、临时安装并测试。全部通过后生成：

```text
dist/xapian-scws2-X.Y.Z.tar.gz
dist/xapian-scws2-X.Y.Z.tar.gz.sha256
dist/xapian-scws2-X.Y.Z.tar.validation.json
```

补丁优先精确匹配版本，否则尝试同主版本中不高于目标的最新补丁；若只有更高版本，则尝试最早一份。仅自动调整 `AC_INIT` 版本字符串，不自动修订 C++ 逻辑。不兼容时返回非零状态，保留日志、工作目录和 `.rej`；修订补丁后用 `--force` 重试。

源码缓存在 `research/downloads/`，工作目录在 `build/release-X.Y.Z-*/`，临时安装不改动系统中的 Xapian。2.1.0 归档校验固定 SHA256，其他版本记录官方 HTTPS 下载的摘要并在复用时核对。已有发行包不会因补丁更新自动失效，需要显式使用 `--force`。

补丁只维护 `configure.ac`、`.lemony`、手写 C++/头文件及 Automake 源清单；不包含 `configure`、`Makefile.in` 或解析器 `.cc` 等生成产物。调整维护源后生成对应版本补丁：

```sh
python3 scripts/gen-patch.py /path/to/pristine/xapian-core-X.Y.Z /path/to/modified/source
python3 scripts/release.py X.Y.Z --force
```

`gen-patch.py` 从维护源的 `configure.ac` 读取版本，默认写入 `patches/xapian-core-X.Y.Z-scws2.patch`。底层 `prepare.py` 负责校验、应用补丁和再生成，`regenerate.py` 单独执行再生成，`package.py` 负责打包；这些底层入口不执行完整构建验证。

发行包附带 `README.scws2.md`、`SCWS2_SOURCE.json` 和 `scws2-tests/`。来源记录按实际制作版本生成，包含上游地址、归档摘要、补丁名称及摘要；验证记录另存于 `dist`。

## 验证

统一制作入口执行分词整合、查询兼容、上游 none/inmemory/glass 后端及 internal/stem/unit 测试。单独验证已安装的库和维护脚本：

```sh
python3 scripts/check.py --scws2-source=/path/to/scws2
python3 -m unittest discover -s tests -p 'test_release.py' -v
```

发行包内安装后检查入口为 `scws2-tests/scripts/check.py`。当前 2.1.0 在 macOS arm64 上通过 55 项整合检查、66 项查询兼容检查及上述上游回归；不代表其他版本、平台或远程后端已验证。

## 许可证

本项目的补丁、脚本和测试采用 GNU GPL 第 2 版或任何后续版本（`GPL-2.0-or-later`），许可证全文见 [COPYING](COPYING)。Xapian 原有代码的版权归各自权利人所有，原有版权及许可声明保持有效。

本项目是独立维护的非官方 Xapian 补丁项目；scws2 核心库及词典不随本项目分发，其许可见各自项目。
