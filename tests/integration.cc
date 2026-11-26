#include <xapian.h>
#include <scws2.h>
#include <cstdlib>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

static unsigned checks = 0;
static void require(bool condition, const char* message) {
    ++checks;
    if (!condition) throw std::runtime_error(message);
}
static bool has(const Xapian::Document& doc, const std::string& term) {
    auto it = doc.termlist_begin();
    it.skip_to(term);
    return it != doc.termlist_end() && *it == term;
}
static std::vector<Xapian::termpos> positions(const Xapian::Document& doc, const std::string& term) {
    auto it = doc.termlist_begin();
    it.skip_to(term);
    if (it == doc.termlist_end() || *it != term) return {};
    std::vector<Xapian::termpos> out;
    for (auto p = it.positionlist_begin(); p != it.positionlist_end(); ++p) out.push_back(*p);
    return out;
}
static unsigned hits(const Xapian::Database& db, const Xapian::Query& q) {
    Xapian::Enquire enq(db);
    enq.set_query(q);
    return enq.get_mset(0, 100).size();
}
int main(int argc, char** argv) {
    try {
        require(argc == 2, "pass fixture XDB2 path");
        Xapian::TermGenerator tg;
        Xapian::QueryParser qp;
        // No API initialization: configure-enabled builds must load defaults.
        Xapian::Document automatic;
        tg.set_document(automatic);
        tg.index_text("中文分词测试 二〇二六年");
        require(has(automatic, "中文") && has(automatic, "分词"), "default dictionary was not used");
        require(has(automatic, "二〇二六年"), "ideographic zero in Chinese quantities");
        require(qp.get_scws2() != nullptr && tg.get_scws2() != nullptr, "lazy contexts");
        tg.load_scws2(argv[1]);
        qp.load_scws2(argv[1]);
        qp.set_default_op(Xapian::Query::OP_AND);
        Xapian::Document doc;
        tg.set_document(doc);
        tg.index_text("南京市长江大桥 HELLO running 中文");
        require(has(doc, "南京市") && has(doc, "长江大桥"), "primary terms");
        require(has(doc, "南京") && has(doc, "市长") && has(doc, "大桥"), "search supplements");
        require(positions(doc, "南京市") == std::vector<Xapian::termpos>{1}, "first primary position");
        require(positions(doc, "长江大桥") == std::vector<Xapian::termpos>{2}, "second primary position");
        require(positions(doc, "市长").empty(), "crossing supplement has positions");
        require(positions(doc, "南京") == std::vector<Xapian::termpos>{1}, "contained supplement owner position");
        require(positions(doc, "京市") == std::vector<Xapian::termpos>{1}, "contained interior supplement position");
        require(positions(doc, "长江") == std::vector<Xapian::termpos>{2} &&
                positions(doc, "大桥") == std::vector<Xapian::termpos>{2}, "second primary supplements");
        require(positions(doc, "hello") == std::vector<Xapian::termpos>{3}, "English position and case");
        require(tg.get_termpos() == 5, "supplements advanced the position counter");
        tg.increase_termpos(10);
        tg.index_text("分词", 1, "S");
        require(positions(doc, "S分词") == std::vector<Xapian::termpos>{16}, "field gap and prefix");
        Xapian::WritableDatabase db("", Xapian::DB_BACKEND_INMEMORY);
        db.add_document(doc);
        qp.set_database(db);
        require(hits(db, qp.parse_query("南京市长江大桥")) == 1, "ordinary primary query");
        require(hits(db, qp.parse_query("市长")) == 1, "crossing supplement not searchable");
        require(hits(db, qp.parse_query("南京")) == 1, "contained supplement not searchable");
        require(hits(db, qp.parse_query("\"南京市长江大桥\"")) == 1, "primary phrase");
        require(hits(db, qp.parse_query("南京市 NEAR 长江大桥")) == 1, "primary NEAR");
        require(hits(db, qp.parse_query("南京 NEAR 大桥")) == 1, "contained supplement NEAR");
        require(hits(db, qp.parse_query("市长 NEAR 大桥")) == 0, "crossing supplement stays non-positional");
        require(hits(db, Xapian::Query(Xapian::Query::OP_PHRASE, Xapian::Query("京市"), Xapian::Query("大桥"))) == 1,
                "direct positional query on a search-only contained term");
        require(hits(db, qp.parse_query("\"长江 大桥\"")) == 0, "same-slot aliases are not adjacent");
        require(hits(db, qp.parse_query("南京大桥")) == 1, "Nanjing bridge AND recall");
        require(hits(db, qp.parse_query("\"南京大桥\"")) == 1, "Nanjing bridge shared-slot phrase");
        require(hits(db, qp.parse_query("\"南京 长江大桥\"")) == 1, "contained supplement phrase alias");
        qp.add_prefix("title", "S");
        require(hits(db, qp.parse_query("title:分词")) == 1, "field query");
        require(hits(db, qp.parse_query("南京市 NOT 市长")) == 0, "boolean NOT supplement");
        require(hits(db, qp.parse_query("南京*", qp.FLAG_DEFAULT | qp.FLAG_WILDCARD)) == 1, "Chinese wildcard");
        // English stays on the upstream tokenizer, including stemming.
        Xapian::Document stemmed;
        tg.set_document(stemmed);
        tg.set_stemmer(Xapian::Stem("english"));
        tg.index_text("running 中文");
        require(has(stemmed, "Zrun") && has(stemmed, "中文") && !has(stemmed, "Z中文"), "English/Chinese stemming");
        // No-position indexing never advances the position counter.
        tg.set_document(stemmed);
        tg.index_text_without_positions("南京市长江大桥");
        require(tg.get_termpos() == 0, "no-position indexing counter");
        // Explicit alternate tokenizers continue to work.
        Xapian::Document ngram;
        tg.set_document(ngram);
        tg.set_flags(tg.FLAG_NGRAMS);
        tg.index_text("中文");
        require(has(ngram, "中") && has(ngram, "文"), "ngram override");
        tg.set_flags(0, 0);
        // Failed dictionary reload preserves the previous context.
        void* previous = qp.get_scws2();
        bool failed = false;
        try { qp.load_scws2("/nonexistent/scws2-test.xdb"); }
        catch (const Xapian::Error&) { failed = true; }
        require(failed && qp.get_scws2() == previous, "failed reload replaced context");
        // Ownership transfer, same-pointer assignment and public custom overlays.
        auto owned = scws2_new();
        require(owned != nullptr && scws2_set_dict(owned, argv[1], 0) == SCWS2_OK, "external context");
        qp.set_scws2(owned);
        qp.set_scws2(owned);
        require(qp.get_scws2() == owned, "context ownership transfer");
        Xapian::QueryParser copy(qp);
        require(copy.get_scws2() == owned, "upstream shared-copy semantics");
        Xapian::Enquire enq(db);
        enq.set_query(Xapian::Query("中文"));
        auto mset = enq.get_mset(0, 10);
        auto snippet = mset.snippet("<p>中文分词测试</p>", 100);
        require(snippet.find("<b>中文</b>") != std::string::npos, "default Chinese highlighting");
        require(snippet.find("&lt;") != std::string::npos, "snippet HTML escaping");
        enq.set_query(Xapian::Query("市长"));
        mset = enq.get_mset(0, 10);
        snippet = mset.snippet("南京市长江大桥", 100);
        require(snippet.find("<b>市长</b>") != std::string::npos, "crossing supplement highlighting");
        enq.set_query(Xapian::Query("南京"));
        mset = enq.get_mset(0, 10);
        snippet = mset.snippet("南京市长江大桥", 100);
        require(snippet.find("<b>南京</b>") != std::string::npos, "contained supplement highlighting");
        require(hits(db, qp.parse_query("南京市 ADJ 长江大桥")) == 1, "primary ADJ");
        Xapian::Document split;
        tg.set_document(split);
        tg.index_text("长江 大桥");
        Xapian::WritableDatabase split_db("", Xapian::DB_BACKEND_INMEMORY);
        split_db.add_document(split);
        require(hits(split_db, qp.parse_query("长江大桥")) == 1, "complete alternative coverage recall");
        qp.set_default_op(Xapian::Query::OP_OR);
        require(hits(db, qp.parse_query("市长")) == 1, "search-only term with OR default");
        Xapian::Document mixed;
        tg.set_document(mixed);
        tg.index_text("中文Hello分词");
        require(has(mixed, "中文") && has(mixed, "hello") && has(mixed, "分词") && tg.get_termpos() == 3,
                "mixed-script token boundaries and positions");
        Xapian::WritableDatabase mixed_db("", Xapian::DB_BACKEND_INMEMORY);
        mixed_db.add_document(mixed);
        qp.set_default_op(Xapian::Query::OP_AND);
        require(hits(mixed_db, qp.parse_query("中文Hello分词")) == 1, "mixed-script ordinary query");
        require(hits(mixed_db, qp.parse_query("\"中文Hello分词\"")) == 1, "mixed-script phrase query");
        // Primary filtering must not give supplements a neighbouring word's slot.
        Xapian::SimpleStopper stop;
        stop.add("南京市");
        tg.set_stopper(&stop);
        tg.set_stopper_strategy(tg.STOP_ALL);
        Xapian::Document stopped;
        tg.set_document(stopped);
        tg.index_text("中文南京市长江大桥");
        require(positions(stopped, "南京").empty() && has(stopped, "南京"), "filtered owner supplement position");
        require(positions(stopped, "大桥") == std::vector<Xapian::termpos>{2} && tg.get_termpos() == 2,
                "filtered primary must not shift later supplements");
        tg.set_stopper(nullptr);
        tg.set_max_word_length(6);
        Xapian::Document limited;
        tg.set_document(limited);
        tg.index_text("南京市长江大桥");
        require(has(limited, "南京") && positions(limited, "南京").empty() && tg.get_termpos() == 0,
                "oversized primary cannot assign supplement positions");
        tg.set_max_word_length(64);
        // Sharing is allowed at the position limit; only a new primary consumes it.
        tg.set_termpos_limit(2);
        Xapian::Document boundary;
        tg.set_document(boundary);
        tg.index_text("南京市长江大桥");
        require(tg.get_termpos() == 2 && positions(boundary, "大桥") == std::vector<Xapian::termpos>{2},
                "supplements at position limit");
        bool overflow = false;
        try { tg.index_text("中文"); } catch (const Xapian::RangeError&) { overflow = true; }
        require(overflow && tg.get_termpos() == 2, "new primary exceeds position limit");
        tg.set_termpos_limit(Xapian::termpos(-1));
        tg.set_stemming_strategy(tg.STEM_ALL);
        Xapian::Document all_stemmed;
        tg.set_document(all_stemmed);
        tg.index_text("南京市长江大桥");
        require(positions(all_stemmed, "南京") == std::vector<Xapian::termpos>{1} &&
                positions(all_stemmed, "大桥") == std::vector<Xapian::termpos>{2}, "Han aliases under STEM_ALL");
        tg.set_stemming_strategy(tg.STEM_SOME);
        // Installed default dictionary confirms the user-facing example too.
        Xapian::TermGenerator default_tg;
        Xapian::QueryParser default_qp;
        Xapian::Document default_doc;
        default_tg.set_document(default_doc);
        default_tg.index_text("南京市长江大桥");
        Xapian::WritableDatabase default_db("", Xapian::DB_BACKEND_INMEMORY);
        default_db.add_document(default_doc);
        default_qp.set_default_op(Xapian::Query::OP_AND);
        require(hits(default_db, default_qp.parse_query("南京大桥")) == 1, "installed default AND example");
        require(hits(default_db, default_qp.parse_query("\"南京大桥\"")) == 1, "installed default phrase example");
        std::cout << checks << " integration checks passed\n";
    } catch (const Xapian::Error& e) { std::cerr << e.get_description() << '\n'; return 1; }
      catch (const std::exception& e) { std::cerr << e.what() << '\n'; return 1; }
}
