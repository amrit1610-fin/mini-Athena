// This file builds the backbone of the pricing functions with arguments
// OptionMetrics can be used further to layout other formulas as well such as Binomial tree, Monte carlo, etc.

#pragma once

namespace pricing {

enum class OptionType {
    Call,
    Put
};

struct OptionMetrics {
    double price;
    double delta;
    double gamma;
    double vega;
    double theta;
    double rho;
};

OptionMetrics BlackScholesPricer(
    double S,
    double K,
    double T,
    double r,
    double sigma,
    OptionType type
);

} // namespace pricing