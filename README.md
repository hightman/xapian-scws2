# xapian-scws2

基于官方 Xapian 2.1.0 的 SCWS2 中文分词补丁项目。维护最小源码补丁、再生成/打包脚本及集成检查，不复制维护一份 Xapian 分支，也不修改 Xunsearch。

最终交付物为 **`xapian-scws2-2.1.0.tar.gz`**，解压目录同名。版本跟随 `xapian-core`，不另设下游版本号；库名、头文件和数据库 API 仍为 Xapian。上游包来源和本机验证的 scws2 安装版本见 [UPSTREAM](UPSTREAM)。

## 补丁与发行流程

1. 补丁只修改 `configure.ac`、`.lemony`、手写 C++/头文件及 Automake 源清单等维护源。`configure`、`config.h.in`、`Makefile.in`、`queryparser_internal.cc` 和 token 生成头由再生成流程产生，不进入补丁；当前源码补丁涉及 12 个文件。
2. 获取官方源码后，先应用补丁，再用 Autotools 和 Xapian 自带 Lemon 生成构建脚本与解析器。发行包包含生成结果，普通用户从发行包编译无需再安装这些生成工具。
3. configure 使用 scws2 的安装元数据：优先读取 `scws2.pc`，无 pkg-config 元数据时按显式 prefix 探测。链接测试包含 `scws2.h`、其依赖的 `scws2_version.h` 和 search/result API，确认头文件和库提供所需接口。
4. 默认词典为 **`SCWS2_PREFIX/etc/dict.xdb`**。默认值取 scws2 的安装 prefix，不随 Xapian prefix 改变；支持显式覆盖。
5. scws2 核心和词典分别构建、分发与安装。集成测试在临时目录编译 scws2 源码中的词典编译器。
6. 工作目录已初始化为 Git 仓库。下载源码、构建目录及发行资产分别放在忽略的 `research/`、`build/`、`dist/` 中。

**本轮不迁移 XS 定制的同义词 scale、全局同义词展开、多词目标扩展、`clear()` 或查询词枚举过滤。** Xapian 上游原有同义词能力保留。对搜索有通用收益的 XS 能力仍可在后续进入本补丁；其中同义词 scale 优先讨论：保留扩展召回，优先主词匹配、弱化同义词排名，并区分人工同义词与分词补词的权重。

## 安装 scws2 核心

以 [scws2 当前说明](https://github.com/hightman/scws2) 为准。核心使用 Autoconf/Automake/Libtool，通过 configure 的 `--prefix` 配置安装前缀。

从 GitHub Releases 获取核心源码包 `scws2-0.x.y.tar.gz` 后，在解压目录执行：

```sh
./configure --prefix=/usr/local/scws2
make -j4
make install
```

核心源码发行包已附带 configure、构建模板及生成的规则表。普通构建需要 C11 编译器、Make、ar 和系统开发工具，不需要 Python 或 Autotools。若使用 Git 检出，则需要 Python、Autoconf、Automake、Libtool，并先执行：

```sh
./bootstrap.sh
./configure --prefix=/usr/local/scws2
make -j4
make check
make install
```

安装内容包括公共头文件 `scws2.h` 和 `scws2_version.h`、Libtool 管理的库、`lib/pkgconfig/scws2.pc` 和 `bin/scws2`。可用 `make install DESTDIR=/tmp/scws2-package` 暂存。核心不下载、构建或安装词典；Xapian 发行包也不内嵌 scws2 或词典。安装目标目录需具备写权限。

## 独立安装词典

词典格式为 XDB2。以下两种方式任选其一，安装 prefix 建议与 scws2 核心相同。

### 使用预构建词典

从 [scws2 Releases](https://github.com/hightman/scws2/releases) 下载 `scws2-dict-YYYYMMDD.tar.gz`，按发布页的 SHA256SUMS 校验，将日期占位符替换为实际文件名：

```sh
tar -xzf scws2-dict-YYYYMMDD.tar.gz
cd scws2-dict-YYYYMMDD
make install PREFIX=/usr/local/scws2
```

预构建词典安装无需 Python、C 编译器或完整 scws2 源码。词典按日期独立发布；核心 Release 若未附带新词典，按发布说明的固定链接获取此前词典，无需追求与核心同日发布。

### 从 scws2 源码构建词典

需要 Python 3.9+、C11 编译器及 Make。在 scws2 源码目录执行：

```sh
cd dict
make
make check
make install PREFIX=/usr/local/scws2
```

`make` 校验缓存并按需下载锁定来源，然后构建 `dict/build/dict.xdb`；核心目录的 `make` 不执行这一步。`dict/` 下的 `make install` 只安装已有产物，不负责下载或构建。安装结果为：

```text
/usr/local/scws2/etc/dict.xdb
/usr/local/scws2/etc/LICENSE.jieba
/usr/local/scws2/etc/manifest.json
```

词典安装使用原子替换，避免截断正在 mmap 的文件。可用 `DESTDIR` 暂存。详情见 [scws2 词典说明](https://github.com/hightman/scws2/blob/main/dict/README.md)。运行验证：

```sh
/usr/local/scws2/bin/scws2 -d /usr/local/scws2/etc/dict.xdb --search -i '中文分词测试'
```

scws2 自身要求调用方指定词典；本补丁由 Xapian 适配层在需要时自动加载配置的默认词典。

## 从发行包构建 Xapian

`xapian-scws2-2.1.0.tar.gz` 已包含重新生成的 configure、Makefile.in、config.h.in 和查询解析器。普通使用者需要支持 C++17 或更新标准的编译器、Make、Xapian 的常规依赖，以及已安装的 scws2 和词典；无需 Autotools、Lemon 或 Python 才能编译这个发行包。

```sh
tar -xzf xapian-scws2-2.1.0.tar.gz
cd xapian-scws2-2.1.0
./configure --prefix=/usr/local/xapian2 --with-scws2=/usr/local/scws2 --disable-documentation
make -j4
make check
make install
```

configure 选项：

- `--with-scws2=PREFIX`：优先使用该 prefix 中的 `scws2.pc`，否则直接探测 `include/` 与 `lib/`。
- `--with-scws2`：从 pkg-config 搜索路径获取 scws2；未找到元数据时尝试 `/usr/local/scws2`。可配合 `PKG_CONFIG_PATH=/custom/scws2/lib/pkgconfig`。
- `--with-scws2-dict=/absolute/path/dict.xdb`：覆盖默认词典路径。配置只检查编译/链接能力，不在配置时强制加载词典；首次中文调用时报告加载错误。
- `--without-scws2`：保持上游分词路径，新增 scws2 API 抛出 `FeatureUnavailableError`。不传 `--with-scws2` 时也不启用。

在限制 `sysctl kern.argmax` 的 macOS 沙箱中，Libtool 的命令长度探测可能失败；本机此环境在 configure 前设置 `lt_cv_sys_max_cmd_len=196608`。正常系统无需照抄该环境变量。

## 生成补丁和发行包

维护者需要 Python 3.12+、patch、C 编译器、Perl、Autoconf、Automake 和 Libtool。macOS 可使用提供 `glibtoolize` 的 GNU Libtool。Lemon 来自 Xapian 源码，无需另行安装。

```sh
mkdir -p research/downloads
curl -fL https://oligarchy.co.uk/xapian/2.1.0/xapian-core-2.1.0.tar.xz \
  -o research/downloads/xapian-core-2.1.0.tar.xz

# 校验上游包、解压、应用零 fuzz 源码补丁，再生成所有必要产物
python3 scripts/prepare.py research/downloads/xapian-core-2.1.0.tar.xz

# 每次均从原始上游包重新准备，生成最终源码发行包
python3 scripts/package.py research/downloads/xapian-core-2.1.0.tar.xz
```

最终文件为 `dist/xapian-scws2-2.1.0.tar.gz`。发行包根目录另附 `README.scws2.md`、`UPSTREAM.scws2` 和 `scws2-tests/`，便于追溯和安装后验证；不附带 scws2 库或基础词典。打包剔除 Autotools 缓存、备份及本机编译出的 Lemon 可执行文件。

补丁在 `patches/xapian-core-2.1.0-scws2.patch`。编辑重新准备出的维护源后，用原版源码目录和修改目录重新生成：

```sh
python3 scripts/gen-patch.py /path/to/pristine/xapian-core-2.1.0 /path/to/modified/source
```

生成清单只列维护源，不包含再生成产物。`scripts/regenerate.py SOURCE` 依次执行上游 preautoreconf、autoreconf 和自带 Lemon；修改 `.lemony` 后应使用此流程，不手改其生成 `.cc`。

## 分词、词项和位置行为

编译启用 scws2 后，`TermGenerator` 和 `QueryParser` 的默认路径自动对连续 Han 字符使用 `SCWS2_SEARCH`，无需先调用 load/set API。英文、数字和查询语法仍由 Xapian 处理；这意味着中英混排边界遵循此组合路径，而不是对整篇查询直接分词。

- 主词携带连续 posting positions。包含于单个主词的补词共享其位置；交叉补词只建立普通词项，不带位置。补词不推进位置计数，输出顺序不改变主词骨架。
- 主词被停用或超长过滤时，其补词不会借用相邻词的位置。前缀、wdf、字段间隔和位置上限沿用 Xapian 约定。
- 中文主词和补词跳过英文 stemming，不额外生成 `Z` 词项，包括 `STEM_ALL` 策略；英文仍正常生成词干。
- 普通查询按默认 AND/OR 组合主词，同时接受 search token 对整个文本段的完整覆盖作为替代。其余补词通过 `OP_AND_MAYBE` 参与评分，不变成额外必选条件。替代覆盖限制为 4096 次访问、64 个分支、128 层；超过限制保留主路径，超过 256 个 token 不枚举覆盖。
- 位置查询按查询主切分构造。包含补词可以参与短语、NEAR、ADJ；同一个主词内的补词共享位置，不视为前后相邻。这是主词粒度的替代词位置，而非字符级邻接：“南京市长江大桥”可被 AND 查询 `南京大桥` 和短语 `"南京大桥"` 命中，“市长”仍无位置。
- 显式 `FLAG_NGRAMS`、`FLAG_WORD_BREAKS` 或上游 `XAPIAN_CJK_NGRAM` 覆盖默认路径；ICU 必须在构建时可用。
- 默认 `MSet::snippet()` 使用同一默认词典，支持主词及补词高亮、HTML 转义和原摘要窗口逻辑，相交命中选择不重叠跨度。但它没有继承 QueryParser 用户词典的接口；自定义词典高亮仍需应用自行处理。

词典、补词或位置策略变化后，应重建索引。重新安装库不会改写已有索引，不同分词策略生成的索引不应混用。

## 新增 API

`QueryParser` 与 `TermGenerator` 都提供：

```cpp
void load_scws2(const char* path = nullptr, bool memory = false);
void set_scws2(void* handle);
void* get_scws2();
```

`load_scws2()` 加载 XDB2 并替换上下文；NULL 使用配置的默认词典，失败保留原上下文。`set_scws2()` 接管 `scws2_t`，同指针重复设置安全，NULL 恢复惰性初始化；不得交给两个独立所有者。`get_scws2()` 返回借用指针，可追加词典或设置选项，不得由调用方释放。

复制 Xapian 对象仍共享其内部状态，因此不能并发操作共享上下文；独立并发任务应分别构建对象。本补丁不要求 scws2 提供 fork。

## 验证

安装后在本项目执行：

```sh
python3 scripts/check.py --scws2-source=/path/to/scws2
```

测试需要 scws2 源码中的 `tools/scws2-dict.c` 来编译离线小词典，不假设该开发工具由核心安装。它还验证已安装的默认词典；测试临时产物自动清理。从发行包运行对应脚本：

```sh
python3 scws2-tests/scripts/check.py --scws2-source=/path/to/scws2
```

验证覆盖默认加载、search 补词、共享/交叉位置、短语/NEAR/ADJ、字段间隔、英文词干、失败保持原状态、所有权、高亮、位置上限、中英混排及“南京大桥”案例。当前实测平台为 macOS arm64；Linux 尚未在本项目实测。

### 本轮实测结果

2026-11-26，macOS arm64，使用 `/usr/local/scws2` 中 pkg-config 版本为 0.1.1 的库：

- 显式 prefix、pkg-config 自动查找、无 pkg-config 时的 prefix 回退、关闭 scws2、自定义词典路径配置均通过；无效 prefix 按预期失败。
- 从生成的 tar.gz 解压后构建共享库和静态库成功；屏蔽 Autotools/Lemon 命令后依然可构建，未触发再生成。
- 安装后的共享库和直接链接两个静态库，分别通过 55 项集成检查。当前 `/usr/local/xapian2` 已更新，默认词典为 `/usr/local/scws2/etc/dict.xdb`。
- 上游 API 回归：none 150 项、inmemory 353 项、glass 444 项通过，按上游条件分别跳过 0/9/4 项；internaltest、stemtest、unittest 通过，stemtest 的外部词典用例按环境跳过。
- 关闭 scws2 的配置及查询/索引相关源码编译通过。本轮没有重新运行远程 TCP 后端或 Linux 验证，不将上述结果等同于全平台全量验收。
