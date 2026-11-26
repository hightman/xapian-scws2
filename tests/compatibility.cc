#include <xapian.h>
#include <algorithm>
#include <cmath>
#include <filesystem>
#include <iostream>
#include <limits>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>

using Xapian::Query;
using Xapian::QueryParser;
static unsigned checks;
static std::filesystem::path workspace;
static Xapian::WritableDatabase database() {
    static unsigned next;
    return Xapian::WritableDatabase((workspace / ("case-"+std::to_string(++next))).string(),
                                   Xapian::DB_BACKEND_GLASS | Xapian::DB_CREATE_OR_OVERWRITE);
}
static void require(bool ok, const char* why) { ++checks; if (!ok) throw std::runtime_error(why); }
static Xapian::docid add(Xapian::WritableDatabase& db, std::initializer_list<const char*> terms) {
    Xapian::Document doc; for (auto term: terms) doc.add_term(term); return db.add_document(doc);
}
static std::map<Xapian::docid,double> weights(const Xapian::Database& db, const Query& query) {
    Xapian::Enquire enq(db); enq.set_query(query); auto m=enq.get_mset(0,100);
    std::map<Xapian::docid,double> out;
    for (auto i=m.begin();i!=m.end();++i) out[*i]=i.get_weight(); return out;
}
static std::vector<std::string> terms(const Query& q, bool main=false) {
    std::vector<std::string> out;
    for (auto i=main?q.get_main_terms_begin():q.get_terms_begin();i!=q.get_terms_end();++i)out.push_back(*i);
    return out;
}
static bool contains(const Query& q,const std::string& term){auto t=terms(q);return std::find(t.begin(),t.end(),term)!=t.end();}
static const unsigned AUTO = QueryParser::FLAG_DEFAULT | QueryParser::FLAG_AUTO_SYNONYMS;
static const unsigned MULTI = QueryParser::FLAG_DEFAULT | QueryParser::FLAG_AUTO_MULTIWORD_SYNONYMS;
static const unsigned EXPLICIT = QueryParser::FLAG_DEFAULT | QueryParser::FLAG_SYNONYM;
static const unsigned FLAGS = QueryParser::SYNONYM_GLOBAL | QueryParser::SYNONYM_MULTIWORD;
int main(int argc,char**argv) {
 try {
    require(argc==3,"pass fixture (or --without-scws2) and a temporary workspace");
    workspace=argv[2];std::filesystem::create_directories(workspace);
    const bool scws=argc>1 && std::string(argv[1])!="--without-scws2";
    auto db=database();
    add(db,{"alpha"});add(db,{"beta"});db.add_synonym("alpha","beta");
    QueryParser qp;qp.set_database(db);qp.set_default_op(Query::OP_AND);
    auto native=weights(db,qp.parse_query("alpha",AUTO));
    require(native.size()==2 && std::abs(native[1]-native[2])<1e-9,"native synonym default");
    qp.set_syn_scale(0.25);
    auto weak=weights(db,qp.parse_query("alpha",AUTO));
    require(weak.size()==2 && weak[1]>weak[2],"original term must outrank equal-stat synonym");
    require(std::abs(weak[2]/weak[1]-0.25)<1e-9,"synonym branch scale is ineffective");
    auto syn_operator=weights(db,qp.parse_query("alpha SYN unused",AUTO));
    require(syn_operator.size()==2 && std::abs(syn_operator[2]/syn_operator[1]-.25)<1e-9,
            "explicit SYN operator swallowed branch scale");
    qp.set_default_op(Query::OP_SYNONYM);
    auto default_syn=weights(db,qp.parse_query("alpha unused",AUTO));
    require(default_syn.size()==2 && std::abs(default_syn[2]/default_syn[1]-.25)<1e-9,
            "default SYNONYM operator swallowed branch scale");
    qp.set_default_op(Query::OP_AND);
    qp.set_syn_scale(2);
    auto strong=weights(db,qp.parse_query("alpha",AUTO));
    require(strong[2]>strong[1] && std::abs(strong[2]/strong[1]-2)<1e-9,"enhanced synonym scale");
    qp.set_syn_scale(0);
    auto zero=weights(db,qp.parse_query("alpha",AUTO));
    require(zero.size()==2 && zero[2]==0 && zero[1]>0,"zero scale must retain recall");
    for (double invalid : {-1.,std::numeric_limits<double>::infinity(),std::numeric_limits<double>::quiet_NaN()}) {
      bool threw=false;try {qp.set_syn_scale(invalid);}catch(const Xapian::InvalidArgumentError&){threw=true;}
      require(threw,"invalid scale accepted");
    }
    require(weights(db,qp.parse_query("alpha",AUTO))[2]==0,"invalid setter changed previous scale");
    auto combined=database();auto both_id=add(combined,{"alpha","beta"});add(combined,{"alpha"});add(combined,{"beta"});
    combined.add_synonym("alpha","beta");QueryParser comb;comb.set_database(combined);comb.set_syn_scale(.25);
    require(std::abs(weights(combined,comb.parse_query("alpha",AUTO))[both_id]-weights(combined,Query("alpha"))[both_id])<1e-9,
            "matching original and synonym must not double-count one concept");
    qp.set_syn_scale(1);
    require(qp.parse_query("alpha",AUTO).get_description().find("SYNONYM")!=std::string::npos,"scale 1 restores native combination");
    require(weights(db,qp.parse_query("alpha")).size()==1,"auto synonyms must remain opt-in");

    auto fields=database();
    auto b=add(fields,{"Bbeta"});add(fields,{"beta"});auto c=add(fields,{"Cbeta"});
    auto g=add(fields,{"Bgamma"});add(fields,{"ZBsprint"});add(fields,{"XFOO:HTTP"});
    fields.add_synonym("alpha","beta");fields.add_synonym("Zrun","Zsprint");fields.add_synonym("web","HTTP");
    QueryParser fp;fp.set_database(fields);fp.add_prefix("title","B");fp.add_prefix("both","B");fp.add_prefix("both","C");fp.add_prefix("long","XFOO");
    require(weights(fields,fp.parse_query("title:alpha",AUTO)).empty(),"global fallback enabled by default");
    fp.set_synonym_flags(QueryParser::SYNONYM_GLOBAL);
    auto global=weights(fields,fp.parse_query("title:alpha",AUTO));
    require(global.size()==1 && global.count(b),"global synonym must stay in field");
    fields.add_synonym("Balpha","Bgamma");
    auto scoped=weights(fields,fp.parse_query("title:alpha",AUTO));
    require(scoped.size()==1 && scoped.count(g),"field-specific records must override global fallback");
    auto both=weights(fields,fp.parse_query("both:alpha",AUTO));
    require(both.size()==2 && both.count(g) && both.count(c),"multiple field prefixes lost");
    fp.set_stemmer(Xapian::Stem("english"));fp.set_stemming_strategy(QueryParser::STEM_SOME);
    require(contains(fp.parse_query("title:running",AUTO),"ZBsprint"),"Z marker must precede field prefix");
    require(!contains(fp.parse_query("title:running",AUTO),"BZsprint"),"incorrect Z marker placement");
    require(contains(fp.parse_query("long:web",AUTO),"XFOO:HTTP"),"uppercase target prefix separator");
    bool invalid_flags=false;try{fp.set_synonym_flags(128);}catch(const Xapian::InvalidArgumentError&){invalid_flags=true;}
    require(invalid_flags,"unknown synonym flag accepted");

    auto multi=database();
    auto pair=add(multi,{"new","york"});auto single=add(multi,{"new"});auto literal=add(multi,{"new york"});
    auto bp=add(multi,{"Bnew","Byork"});auto cp=add(multi,{"Cnew","Cyork"});add(multi,{"Bnew","Cyork"});
    multi.add_synonym("alias","new york");multi.add_synonym("hello world","new york");
    multi.add_synonym("spaces","  new\t york  ");multi.add_synonym("blank"," \t ");
    QueryParser mp;mp.set_database(multi);mp.set_default_op(Query::OP_AND);mp.add_prefix("both","B");mp.add_prefix("both","C");
    require(weights(multi,mp.parse_query("alias",AUTO)).count(literal)==1,"default must preserve opaque stored targets");
    mp.set_synonym_flags(FLAGS);
    auto and_q=weights(multi,mp.parse_query("alias",AUTO));
    require(and_q.size()==1 && and_q.count(pair),"multiword target AND semantics");
    require(weights(multi,mp.parse_query("spaces",AUTO)).count(pair)==1,"target whitespace splitting");
    require(weights(multi,mp.parse_query("blank",AUTO)).empty(),"blank target must not become MatchAll");
    auto prefixed=weights(multi,mp.parse_query("both:alias",AUTO));
    require(prefixed.size()==2 && prefixed.count(bp) && prefixed.count(cp),"multiword targets mixed field prefixes");
    auto source=weights(multi,mp.parse_query("hello world",MULTI));
    require(source.size()==1 && source.count(pair),"automatic multiword source");
    auto phrase=weights(multi,mp.parse_query("~both:\"hello world\"",EXPLICIT));
    require(phrase.size()==2 && phrase.count(bp) && phrase.count(cp),"explicit phrase synonym must preserve all prefixes");
    QueryParser native_multi;native_multi.set_database(multi);native_multi.add_prefix("title","B");
    native_multi.set_default_op(Query::OP_AND);
    auto native_before=weights(multi,native_multi.parse_query("title:(hello world)",MULTI));
    native_multi.set_syn_scale(.25);
    auto native_after=weights(multi,native_multi.parse_query("title:(hello world)",MULTI));
    require(native_before.size()==native_after.size() && native_before.count(literal) && native_after.count(literal),
            "scale alone changed native prefixed multiword-source recall");
    native_multi.set_synonym_flags(QueryParser::SYNONYM_MULTIWORD);
    auto target_only=weights(multi,native_multi.parse_query("title:(hello world)",MULTI));
    require(target_only.size()==1 && target_only.count(pair),"target splitting changed native source lookup policy");
    native_multi.set_synonym_flags(FLAGS);
    auto field_target=weights(multi,native_multi.parse_query("title:(hello world)",MULTI));
    require(field_target.size()==1 && field_target.count(bp),"global fallback must attach field to multiword source targets");
    mp.set_default_op(Query::OP_OR);
    auto or_q=weights(multi,mp.parse_query("alias",AUTO));
    require(or_q.count(pair) && or_q.count(single) && !or_q.count(literal),"multiword target OR semantics");
    mp.set_default_op(Query::OP_AND);mp.set_syn_scale(0);
    auto zero_multi=weights(multi,mp.parse_query("hello world",MULTI));
    require(zero_multi.count(pair) && zero_multi[pair]==0,"multiword source scale and recall");
    mp.set_syn_scale(1);
    multi.add_synonym("Bscoped source","Bnew Byork");
    auto scoped_source=weights(multi,mp.parse_query("both:(scoped source)",MULTI));
    require(scoped_source.size()==1 && scoped_source.count(bp),"scoped multiword source lookup");

    auto positional=database();Xapian::Document posdoc;
    posdoc.add_posting("new",1);posdoc.add_posting("york",2);positional.add_document(posdoc);
    positional.add_synonym("hello world","new york");
    QueryParser pp;pp.set_database(positional);pp.set_synonym_flags(FLAGS);pp.set_default_op(Query::OP_NEAR);
    require(weights(positional,pp.parse_query("hello world",MULTI)).size()==1,
            "multiword synonym with positional default operator");

    Query original("alpha",1,1),negative("negative",1,2),optional("optional",1,3),other("other",1,4);
    Query tree(Query::OP_OR,Query(Query::OP_SCALE_WEIGHT,Query(Query::OP_AND_MAYBE,Query(Query::OP_AND_NOT,original,negative),optional),0.5),other);
    require(terms(tree)==std::vector<std::string>({"alpha","negative","optional","other"}),"original term enumeration changed");
    require(terms(tree,true)==std::vector<std::string>({"alpha","other"}),"main branch enumeration");
    require(terms(Query::unserialise(tree.serialise()),true)==terms(tree,true),"main terms after serialization");
    require(terms(Query(Query::OP_FILTER,original,negative),true).size()==2,"filters determine matches and must be retained");
    require(Query().get_main_terms_begin()==Query().get_main_terms_end(),"empty main terms");
    Query same(Query::OP_AND,original,Query("alpha",1,1));
    require(terms(same,true)==terms(same),"position-based duplicate handling");

    QueryParser reset;reset.set_database(db);reset.set_stemmer(Xapian::Stem("english"));reset.set_default_op(Query::OP_AND);
    reset.set_synonym_flags(FLAGS);reset.set_syn_scale(.2);reset.set_scws2_scale(.2);reset.add_prefix("title","B");
    reset.add_rangeprocessor(new Xapian::NumberRangeProcessor(0));
    require(reset.parse_query("1..3").get_type()==Query::OP_VALUE_RANGE,"range test setup");
    reset.parse_query("running");require(reset.unstem_begin("Zrun")!=reset.unstem_end("Zrun"),"unstem setup");
    void* ctx=nullptr;if(scws){reset.load_scws2(argv[1]);ctx=reset.get_scws2();}
    QueryParser shared(reset);shared.clear();
    require(reset.unstem_begin("Zrun")==reset.unstem_end("Zrun"),"clear unstem/shared internals");
    require(reset.parse_query("1..3").get_type()!=Query::OP_VALUE_RANGE,"clear range processors");
    require(!contains(reset.parse_query("title:alpha"),"Balpha"),"clear field map");
    require(contains(reset.parse_query("running"),"Zrun"),"clear must preserve stemmer");
    reset.set_stemming_strategy(QueryParser::STEM_NONE);
    auto after=weights(db,reset.parse_query("alpha",AUTO));
    require(after.size()==2 && std::abs(after[1]-after[2])<1e-9,"clear must reset scale but preserve database");
    reset.add_prefix("title","B");require(weights(db,reset.parse_query("title:alpha",AUTO)).empty(),"clear synonym flags");
    if(scws)require(reset.get_scws2()==ctx,"clear must preserve SCWS2 context");
    else{bool threw=false;try{reset.get_scws2();}catch(const Xapian::FeatureUnavailableError&){threw=true;}require(threw,"disabled SCWS2 API");}

    if(scws){
      auto han=database();Xapian::TermGenerator tg;tg.load_scws2(argv[1]);
      for(auto text:{"中文","分词"}){Xapian::Document d;tg.set_document(d);tg.index_text(text);han.add_document(d);}
      han.add_synonym("中文","分词");QueryParser hp;hp.load_scws2(argv[1]);hp.set_database(han);hp.set_syn_scale(.25);
      auto hw=weights(han,hp.parse_query("中文",AUTO));
      require(hw.size()==2 && hw[1]>hw[2] && std::abs(hw[2]/hw[1]-.25)<1e-9,"Chinese synonym weighting");
      require(weights(han,hp.parse_query("~中文",EXPLICIT)).size()==2,"explicit Chinese synonym syntax");
      Xapian::SimpleStopper chinese_stop;chinese_stop.add("中文");hp.set_stopper(&chinese_stop);
      require(weights(han,hp.parse_query("~中文",EXPLICIT)).size()==2,"explicit Chinese synonym must bypass normal stop list");
      hp.set_stopper(nullptr);
      auto compound=database();
      for(auto text:{"南京市长江大桥","测试长江大桥"}){Xapian::Document d;tg.set_document(d);tg.index_text(text);compound.add_document(d);}
      compound.add_synonym("南京市","测试");hp.set_database(compound);hp.set_default_op(Query::OP_AND);hp.set_syn_scale(.8);
      auto high=weights(compound,hp.parse_query("南京市长江大桥",AUTO));hp.set_syn_scale(.2);
      auto low=weights(compound,hp.parse_query("南京市长江大桥",AUTO));
      require(high.size()==2 && low.size()==2 && low[2]<high[2],"outer SCWS alternatives swallowed synonym scale");
      hp.set_syn_scale(1);hp.set_scws2_scale(.5);
      auto half=weights(compound,hp.parse_query("市长"));hp.set_scws2_scale(.25);
      auto quarter=weights(compound,hp.parse_query("市长"));
      require(half.size()==1 && quarter.size()==1 && std::abs(quarter[1]/half[1]-.5)<1e-9,"SCWS alternative scaling");
      hp.set_scws2_scale(0);auto hz=weights(compound,hp.parse_query("市长"));require(hz.size()==1&&hz[1]==0,"SCWS zero scale recall");
      hp.clear();require(weights(compound,hp.parse_query("市长"))[1]>0,"clear must reset SCWS scale");
      bool bad=false;try{hp.set_scws2_scale(-1);}catch(const Xapian::InvalidArgumentError&){bad=true;}require(bad,"invalid SCWS scale");
      auto hmulti=database();add(hmulti,{"测试"});hmulti.add_synonym("中文 分词","测试");
      hp.set_database(hmulti);
      require(weights(hmulti,hp.parse_query("中文分词",MULTI)).empty(),"native Chinese source baseline");
      hp.set_syn_scale(.25);
      require(weights(hmulti,hp.parse_query("中文分词",MULTI)).empty(),"scale alone enabled Chinese source layout");
      hp.set_syn_scale(1);hp.set_synonym_flags(FLAGS);
      require(weights(hmulti,hp.parse_query("中文分词",MULTI)).size()==1,"Chinese full-span multiword source");
      require(weights(hmulti,hp.parse_query("\"中文分词\"",MULTI)).empty(),"literal phrase must not auto-expand");
      auto mixed_scales=database();
      for(auto text:{"南京市长江大桥","南京市长江 大桥","测试"}) {
        Xapian::Document d;tg.set_document(d);tg.index_text(text);mixed_scales.add_document(d);
      }
      mixed_scales.add_synonym("南京市 长江大桥","测试");hp.set_database(mixed_scales);hp.set_default_op(Query::OP_AND);
      hp.set_syn_scale(1);hp.set_scws2_scale(.8);auto ms_high=weights(mixed_scales,hp.parse_query("南京市长江大桥",MULTI));
      hp.set_scws2_scale(.2);auto ms_low=weights(mixed_scales,hp.parse_query("南京市长江大桥",MULTI));
      require(ms_high.size()==3 && ms_low.size()==3 && std::abs(ms_low[2]/ms_high[2]-.25)<1e-9,
              "whole-span database synonym swallowed independent SCWS scale");
      require(std::abs(ms_low[3]-ms_high[3])<1e-9,"SCWS scale changed a database-only synonym score");
    }
    std::cout<<checks<<" compatibility checks passed\n";
 }catch(const Xapian::Error&e){std::cerr<<e.get_description()<<'\n';return 1;}
 catch(const std::exception&e){std::cerr<<e.what()<<'\n';return 1;}
}
