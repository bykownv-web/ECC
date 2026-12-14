// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "JarvisKit",
    platforms: [
        .iOS(.v17),
        .macOS(.v12)
    ],
    products: [
        .library(name: "JarvisKit", targets: ["JarvisKit"])
    ],
    targets: [
        .target(name: "JarvisKit"),
        .testTarget(name: "JarvisKitTests", dependencies: ["JarvisKit"])
    ]
)
