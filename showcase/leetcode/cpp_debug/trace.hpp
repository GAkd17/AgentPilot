#pragma once
#include <bits/stdc++.h>
#include <bitset>
#include <climits>
#include <cmath>
#include <functional>
#include <iomanip>
#include <list>
#include <optional>
#include <ranges>
#include <sstream>
#include <tuple>
#include <variant>
using namespace std;
namespace AT {
int serial = 0, count = 0, call = -1, depth = 0;
struct Invocation {
    int id = ++serial;
    Invocation() { ++depth; }
    ~Invocation() { --depth; }
};
size_t limit = 64;
function<string()> root = [] { return "null"; };
vector<function<string()>> nodes;
unordered_map<const void *, int> ids;
void drop(const void *p) {
    auto it = ids.find(p);
    if (it != ids.end()) {
        nodes[it->second] = nullptr;
        ids.erase(it);
    }
}
} // namespace AT
struct ListNode {
    int val;
    ListNode *next;
    ListNode(int x = 0, ListNode *p = nullptr) : val(x), next(p) {}
    ~ListNode() { AT::drop(this); }
};
struct TreeNode {
    int val;
    TreeNode *left, *right;
    TreeNode(int x = 0, TreeNode *l = nullptr, TreeNode *r = nullptr) : val(x), left(l), right(r) {}
    ~TreeNode() { AT::drop(this); }
};
struct Node {
    int val;
    Node *next = nullptr, *random = nullptr;
    Node(int x = 0) : val(x) {}
    ~Node() { AT::drop(this); }
};
namespace AT {
string q(const string &s) {
    string out = "\"";
    for (unsigned char c : s) {
        if (c == '\\' || c == '"')
            out += '\\';
        if (c < 32) {
            char a[7];
            snprintf(a, 7, "\\u%04x", c);
            out += a;
        } else
            out += c;
    }
    return out + '"';
}
template <class T> string id(T *p) {
    if (!p)
        return "null";
    if (ids.count(p))
        return to_string(ids[p]);
    int i = nodes.size();
    ids[p] = i;
    nodes.emplace_back([p, i] {
        string a, b = "null";
        if constexpr (is_same_v<T, TreeNode>) {
            a = id(p->left);
            b = id(p->right);
        } else {
            a = id(p->next);
            if constexpr (is_same_v<T, Node>)
                b = id(p->random);
        }
        return "[" + to_string(i) + "," + to_string(p->val) + "," + a + "," + b + "]";
    });
    return to_string(i);
}
string graph() {
    string s = "[";
    for (size_t i = 0; i < nodes.size() && i < 2048; i++) {
        auto visit = nodes[i];
        if (visit) {
            if (s.size() > 1)
                s += ',';
            s += visit();
        }
    }
    return s + "]";
}
template <class T, class = void> struct sequence : false_type {};
template <class T> struct sequence<T, void_t<decltype(declval<T>().begin())>> : true_type {};
template <class T, class = void> struct mapping : false_type {};
template <class T> struct mapping<T, void_t<typename T::mapped_type>> : true_type {};
template <class T> string val(const T &x);
template <class A, class B> string val(const pair<A, B> &x) {
    return "[" + val(x.first) + "," + val(x.second) + "]";
}
template <class T> string val(const T &x) {
    if constexpr (is_same_v<T, bool>)
        return x ? "true" : "false";
    else if constexpr (is_same_v<T, char>)
        return q(string(1, x));
    else if constexpr (is_arithmetic_v<T>)
        return isfinite(x) ? to_string(x) : q(to_string(x));
    else if constexpr (is_same_v<T, string>)
        return q(x);
    else if constexpr (is_same_v<T, TreeNode *> || is_same_v<T, ListNode *> || is_same_v<T, Node *>)
        return x ? "{\"$ref\":" + id(x) + "}" : "null";
    else if constexpr (is_same_v<T, nullptr_t>)
        return "null";
    else if constexpr (mapping<T>::value) {
        size_t n = 0;
        string b = "{";
        for (const auto &e : x) {
            if (n >= limit)
                break;
            if (n++)
                b += ',';
            auto key = val(e.first);
            b += (key.front() == '"' ? key : q(key)) + ":" + val(e.second);
        }
        return b + "}";
    } else if constexpr (sequence<T>::value || is_array_v<T>) {
        size_t n = 0;
        string b = "[";
        for (const auto &v : x) {
            if (n)
                b += ',';
            if (n++ >= limit) {
                b += q("…");
                break;
            }
            b += val(v);
        }
        return b + "]";
    } else
        return q("…");
}
template <class T, class C> string val(stack<T, C> x) {
    vector<T> items;
    while (!x.empty() && items.size() < limit) {
        items.push_back(x.top());
        x.pop();
    }
    reverse(items.begin(), items.end());
    return val(items);
}
template <class T, class C> string val(queue<T, C> x) {
    vector<T> items;
    while (!x.empty() && items.size() < limit) {
        items.push_back(x.front());
        x.pop();
    }
    return val(items);
}
template <class T, class C, class Compare> string val(priority_queue<T, C, Compare> x) {
    vector<T> items;
    while (!x.empty() && items.size() < limit) {
        items.push_back(x.top());
        x.pop();
    }
    return val(items);
}
// Keep trace data separate from arbitrary user output in a browser.
extern "C" __attribute__((import_module("atlas"), import_name("event")))
void atlas_event(const char *, size_t);
void emit(const string &s) { atlas_event(s.data(), s.size()); }
void step(string k, int l, int i, string fn, initializer_list<pair<string, string>> vars) {
    if (++count > 1200) {
        emit("[\"limit\"]");
        exit(0);
    }
    string b = "{";
    for (const auto &p : vars) {
        if (b.size() > 1)
            b += ',';
        b += q(p.first) + ":" + p.second;
    }
    string orig = root();
    emit("[" + q(k) + "," + to_string(l) + "," + to_string(i) + "," + q(fn) + "," +
         to_string(call) + "," + b + "}," + orig + "," + graph() + "," + to_string(depth) + "]");
}
template <class T> string method(const T &result) {
    auto s = val(result);
    if constexpr (!is_same_v<T, nullptr_t>) {
        emit("[\"d\"," + to_string(call) + "," + s + "]");
    }
    return s;
}
// Keep the full length and the most recent accesses when the chart is sampled.
const vector<int> *input = nullptr;
deque<size_t> recent;
string sample() {
    const auto &v = *input;
    if (v.size() <= limit || limit > 64)
        return val(v);
    set<size_t> slots(recent.begin(), recent.end());
    for (size_t i = 0; i < 26; ++i)
        slots.insert(i * (v.size() - 1) / 25);
    vector<pair<size_t, int>> bars;
    for (auto i : slots)
        if (i < v.size())
            bars.emplace_back(i, v[i]);
    return "{\"$length\":" + to_string(v.size()) + ",\"$bars\":" + val(bars) + "}";
}
template <class T> T idx(string a, string b, T i) {
    string observed = "null";
    if constexpr (is_integral_v<T>) {
        if (input && a[0] != '@' && size_t(i) < input->size()) {
            recent.push_back(size_t(i));
            if (recent.size() > 8)
                recent.pop_front();
            observed = val((*input)[size_t(i)]);
        }
    }
    emit("[\"i\"," + q(a) + "," + q(b) + "," + val(i) + "," + observed + "]");
    return i;
}
template <class X, class Y> bool compare(string op, string a, string b, X x, Y y) {
    bool v = op == "<"    ? x < y
             : op == "<=" ? x <= y
             : op == ">"  ? x > y
             : op == ">=" ? x >= y
             : op == "!=" ? x != y
                          : x == y;
    emit("[\"c\"," + q(op) + "," + q(a) + "," + val(x) + "," + q(b) + "," + val(y) + "," + val(v) +
         "]");
    return v;
}
template <class X, class Y> auto mul(string a, X x, string b, Y y) {
    emit("[\"m\"," + q(a) + "," + val(x) + "," + q(b) + "," + val(y) + "]");
    return x * y;
}
template <class X, class Y> auto sub(string a, X x, string b, Y y) {
    auto d = x - y;
    emit("[\"s\"," + q(a) + "," + val(x) + "," + q(b) + "," + val(y) + "," + val(d) + "]");
    return d;
}
template <class T> void finish(const T &v) {
    limit = 100001;
    string ans = val(v), orig = root();
    emit("[\"z\"," + ans + "," + orig + "," + graph() + "]");
}
} // namespace AT
