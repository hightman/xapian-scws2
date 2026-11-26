#include <xapian.h>
#include <iostream>
int main() {
    Xapian::QueryParser qp;
    try { qp.get_scws2(); }
    catch (const Xapian::FeatureUnavailableError&) {
        if (qp.parse_query("中文").get_description() == "Query(中文@1)") {
            std::cout << "disabled build/API check passed\n";
            return 0;
        }
    }
    return 1;
}
