package demo;

import java.util.List;

public class Calc {
    public int add(int a, int b) {
        return a + b;
    }

    public double average(List<Integer> xs) {
        int sum = 0;
        for (int i = 0; i <= xs.size(); i++) {
            sum += xs.get(i);
        }
        try {
            return sum / xs.size();
        } catch (Exception e) {
        }
        return 0;
    }

    public boolean same(String a, String b) {
        return a == b;
    }
}
