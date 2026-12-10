// 函式命名銳評的練習檔
// 選一個函式（整段選取、只選函式名稱、或把游標放在函式裡都可以）→ 按右鍵 →「銳評這個函式名稱」。
// 右邊會開出面板：分數、一句銳評、為什麼、更好的名字。看建議之前，先想想你會怎麼取。
#include <algorithm>
#include <iostream>
#include <vector>
using namespace std;

// ① 你猜 solve 在解什麼？
long long solve(const vector<int>& a) {
    long long best = a[0], cur = 0;
    for (int x : a) {
        cur = max<long long>(cur + x, x);
        best = max(best, cur);
    }
    return best;
}

// ② check 在檢查什麼？呼叫完，a 還是原本的樣子嗎？
bool check(vector<int>& a, int k, long long limit) {
    sort(a.begin(), a.end());
    long long sum = 0;
    for (int i = 0; i < k && i < (int)a.size(); i++) sum += a[i];
    return sum <= limit;
}

// ③ isPrime 回傳的是什麼？
int isPrime(int n) {
    for (int d = 2; (long long)d * d <= n; d++)
        if (n % d == 0) return d;
    return n;
}

// ④ f 是……？
int f(unsigned x) {
    int c = 0;
    while (x) {
        x &= x - 1;
        c++;
    }
    return c;
}

// ⑤ 這個應該很難挑剔吧？
int gcd(int a, int b) { return b == 0 ? a : gcd(b, a % b); }

int main() {
    int n;
    if (!(cin >> n) || n <= 0) return 0;
    vector<int> a(n);
    for (int& x : a) cin >> x;

    // ⑥ 具名 lambda 也可以評：go 要去哪裡？（把 0..n-1 當成一棵完全二元樹）
    vector<vector<int>> child(n);
    for (int i = 1; i < n; i++) child[(i - 1) / 2].push_back(i);
    vector<int> sz(n, 1);
    auto go = [&](auto&& self, int u) -> void {
        for (int v : child[u]) {
            self(self, v);
            sz[u] += sz[v];
        }
    };
    go(go, 0);

    cout << solve(a) << " " << isPrime(n) << " " << f(n) << " " << gcd(a[0], n) << " " << sz[0] << "\n";
    cout << (check(a, 2, 10) ? "YES" : "NO") << "\n";
}
