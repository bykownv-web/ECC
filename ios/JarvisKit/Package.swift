// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "JarvisKit",
    products: [
        .library(name: "JarvisKit", targets: ["JarvisKit"])
    ],
    targets: [
        .target(name: "JarvisKit"),
        .testTarget(name: "JarvisKitTests", dependencies: ["JarvisKit"])
    ]
)
